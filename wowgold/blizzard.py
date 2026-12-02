"""Minimal Blizzard Battle.net API client (stdlib only).

WoW: Forever uses its own namespaces: static-forever-{region}, dynamic-forever-{region}
and profile-forever-{region}. None of this is officially documented yet; the paths used
here are the ones the community confirmed in Nov 2026.
"""
import base64
import gzip
import http.client
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from email.utils import formatdate, parsedate_to_datetime

from . import config

USER_AGENT = "wowgold-local/1.0"


class ApiError(Exception):
    def __init__(self, status, url, detail=""):
        super().__init__(f"HTTP {status} from {url.split('?')[0]} {detail}".strip())
        self.status = status


class AuthError(ApiError):
    pass


class RateLimiter:
    """Spaces requests evenly. Blizzard allows 100 req/s and 36,000 req/hour per client."""

    def __init__(self, per_second):
        self.interval = 1.0 / per_second
        self.lock = threading.Lock()
        self.next_at = 0.0

    def wait(self):
        with self.lock:
            now = time.monotonic()
            at = max(now, self.next_at)
            self.next_at = at + self.interval
        if at > now:
            time.sleep(at - now)


class Response:
    def __init__(self, status, data, last_modified):
        self.status = status
        self.data = data
        self.last_modified = last_modified  # unix seconds or None


class BlizzardClient:
    def __init__(self, client_id, client_secret, region, locale="en_US", per_second=40):
        self.client_id = client_id
        self.client_secret = client_secret
        self.region = region
        self.locale = locale
        self.limiter = RateLimiter(per_second)
        self._token = None
        self._token_exp = 0
        self._margin = 300
        self.token_issued = 0
        self.renewals = 0
        self._token_lock = threading.Lock()

    @property
    def base(self):
        return (config.API_BASE or f"https://{self.region}.api.blizzard.com").rstrip("/")

    def ns(self, kind):
        """kind: static | dynamic | profile | static-classic1x"""
        if kind == "static-classic1x":
            return f"static-classic1x-{self.region}"
        return f"{kind}-forever-{self.region}"

    # ---- auth -----------------------------------------------------------------
    ROTATE_BEFORE = 1800  # rotate this many seconds before the token really expires

    def _oauth(self, path, data):
        """POST to Blizzard's OAuth server (token, check_token, revoke) with our credentials."""
        basic = base64.b64encode(f"{self.client_id}:{self.client_secret}".encode()).decode()
        url = config.OAUTH_URL.rsplit("/", 1)[0] + path
        req = urllib.request.Request(
            url, data=urllib.parse.urlencode(data).encode(), method="POST",
            headers={"Authorization": f"Basic {basic}", "Content-Type": "application/x-www-form-urlencoded",
                     "User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}

    def token(self, force=False):
        """A valid access token.

        Blizzard's access tokens last 24 hours, but asking again while one is valid returns the
        SAME token (always reported as "24 hours"). So, about 30 minutes before the real expiry
        (read from Blizzard's check_token), the old token is revoked and a genuinely new one is
        requested: rotation happens before expiry, without a single failed request. If Blizzard
        rejects a token anyway (401), get() calls this with force=True right away.
        The client ID and secret themselves never change here."""
        with self._token_lock:
            now = time.time()
            if not force and self._token and now < self._token_exp - self._margin:
                return self._token
            rotated = False
            if self._token and not force and now < self._token_exp:
                try:  # still valid: revoke it so Blizzard issues a new one instead of the same
                    self._oauth("/revoke", {"token": self._token})
                    rotated = True
                except (urllib.error.URLError, OSError, ValueError):
                    pass
            try:
                body = self._oauth("/token", {"grant_type": "client_credentials"})
            except urllib.error.HTTPError as e:
                raise AuthError(e.code, config.OAUTH_URL, "- check your client ID and secret") from None
            except (urllib.error.URLError, OSError) as e:
                raise ApiError(0, config.OAUTH_URL, f"({getattr(e, 'reason', e)})") from None
            self._token = body["access_token"]
            self.token_issued = time.time()
            expires = self.token_issued + max(1, int(body.get("expires_in", 3600)))
            try:  # the real expiry (expires_in is always "24h", even for a reused token)
                real = self._oauth("/check_token", {"token": self._token}).get("exp")
                if real:
                    expires = min(expires, float(real))
            except (urllib.error.URLError, OSError, ValueError):
                pass
            self._token_exp = expires
            lifetime = max(1, expires - self.token_issued)
            self._margin = min(self.ROTATE_BEFORE, lifetime * 0.1)
            self.renewals += 1
            print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} Blizzard access token "
                  f"{'rotated (old one revoked)' if rotated else 'renewed'} for {self.region.upper()} "
                  f"(valid {int(lifetime) // 3600}h {int(lifetime) % 3600 // 60}m)", flush=True)
            return self._token

    def token_info(self):
        if not self._token:
            return None
        return {"region": self.region, "issued_at": int(self.token_issued),
                "expires_at": int(self._token_exp), "renewals": self.renewals}

    # ---- requests -------------------------------------------------------------
    def get(self, path, kind, params=None, if_modified_since=None, timeout=120):
        """GET a JSON resource. Returns Response; status 304 has data=None.
        Raises ApiError for 4xx/5xx after retries (404 is raised immediately)."""
        q = {"namespace": self.ns(kind), "locale": self.locale}
        if params:
            q.update(params)
        url = f"{self.base}{path}?{urllib.parse.urlencode(q)}"
        attempt = 0
        refreshed = False
        while True:
            attempt += 1
            self.limiter.wait()
            headers = {
                "Authorization": f"Bearer {self.token()}",
                "Accept-Encoding": "gzip",
                "User-Agent": USER_AGENT,
            }
            if if_modified_since:
                headers["If-Modified-Since"] = formatdate(if_modified_since, usegmt=True)
            req = urllib.request.Request(url, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    # read + decompress + parse all inside the retry: a ~9 MB download can be
                    # cut off mid-way (IncompleteRead, truncated gzip, half a JSON document)
                    raw = r.read()
                    if r.headers.get("Content-Encoding") == "gzip":
                        raw = gzip.decompress(raw)
                    return Response(r.status, json.loads(raw), _parse_lm(r.headers.get("Last-Modified")))
            except urllib.error.HTTPError as e:
                if e.code == 304:
                    return Response(304, None, if_modified_since)
                if e.code == 401 and not refreshed:
                    refreshed = True
                    self.token(force=True)
                    continue
                if e.code in (429, 500, 502, 503, 504) and attempt < 5:
                    wait = _retry_after(e.headers.get("Retry-After")) if e.code == 429 else None
                    time.sleep(wait if wait is not None else min(30, 1.5 ** attempt + (2 if e.code == 429 else 0)))
                    continue
                raise ApiError(e.code, url) from None
            except (urllib.error.URLError, http.client.HTTPException, OSError, EOFError, zlib.error,
                    json.JSONDecodeError) as e:
                if attempt < 4:
                    time.sleep(2 * attempt)
                    continue
                raise ApiError(0, url, f"({getattr(e, 'reason', None) or type(e).__name__}: {e})") from None

    def get_json(self, path, kind, **kw):
        return self.get(path, kind, **kw).data

    def get_many(self, jobs, fn, workers=12, progress=None):
        """Run fn(job) for each job concurrently. Returns {job: result or exception}."""
        out = {}
        done = 0
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(fn, j): j for j in jobs}
            for fut in as_completed(futures):
                j = futures[fut]
                try:
                    out[j] = fut.result()
                except Exception as e:  # noqa: BLE001 - surfaced per job to the caller
                    out[j] = e
                done += 1
                if progress:
                    progress(done, len(futures))
        return out


def _retry_after(value):
    try:
        return min(60.0, max(0.0, float(value)))
    except (TypeError, ValueError):
        return None


def _parse_lm(value):
    if not value:
        return None
    try:
        return int(parsedate_to_datetime(value).timestamp())
    except (TypeError, ValueError):
        return None
