"""Phone access while you're away from home, through Tailscale.

The app keeps listening on 127.0.0.1 only. `tailscale serve --bg 8650` publishes it, over
HTTPS, to the devices signed in to your own Tailscale account (nobody else can reach it and no
router ports are opened). Requests that arrive that way carry your machine's *.ts.net name as
their Host; the app answers them only while Phone access is on, and only after a password login.

Phone sessions can use everything except settings that only make sense at the PC: the API key,
the background switch, restarting or quitting, installing the addon and Phone access itself.
"""
import hashlib
import hmac
import json
import secrets
import shutil
import subprocess
import threading
import time

from . import config

ITERATIONS = 200_000
SESSION_DAYS = 30
COOKIE = "wgf_session"
MIN_PASSWORD = 8
# login attempts: 5 a minute per client, then a growing lockout
MAX_TRIES = 5
WINDOW = 60
LOCAL_HOSTS = ("127.0.0.1", "localhost", "[::1]")
PC_ONLY = {("POST", "/api/credentials"), ("POST", "/api/background"), ("POST", "/api/app"),
           ("POST", "/api/remote"), ("POST", "/api/addon"), ("POST", "/api/resync"),
           ("POST", "/api/update"), ("POST", "/api/feed")}

_lock = threading.Lock()
_tries = {}  # client -> [timestamps of failed logins], lockout until


def hash_password(password, salt=None, iterations=ITERATIONS):
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), iterations)
    return f"pbkdf2_sha256${iterations}${salt}${dk.hex()}"


def verify_password(password, stored):
    try:
        algo, iterations, salt, want = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        got = hash_password(password, salt, int(iterations)).split("$")[3]
        return hmac.compare_digest(got, want)
    except (ValueError, AttributeError, TypeError):
        return False


# ---- settings (in config.json, next to the API key) ---------------------------------------

def settings():
    return dict(config._read().get("remote") or {})


def _save(changes):
    config.guard(config.CONFIG_PATH)
    with config._lock:
        cfg = config._read()
        r = dict(cfg.get("remote") or {})
        r.update(changes)
        cfg["remote"] = r
        config.CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = config.CONFIG_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg, indent=2))
        try:
            import os
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(config.CONFIG_PATH)


def enabled():
    s = settings()
    return bool(s.get("enabled") and s.get("password_hash"))


def set_password(password):
    if not isinstance(password, str) or len(password) < MIN_PASSWORD:
        raise ValueError(f"Use a password of at least {MIN_PASSWORD} characters.")
    _save({"password_hash": hash_password(password), "sessions": {}})  # new password signs everyone out


def set_enabled(on):
    if on and not settings().get("password_hash"):
        raise ValueError("Set a password first.")
    _save({"enabled": bool(on)})


def sign_out_all():
    _save({"sessions": {}})


# ---- sessions ---------------------------------------------------------------------------------

def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def login(password, client, now=None):
    """-> session token, or raises PermissionError (wrong password / too many tries)."""
    now = now or time.time()
    with _lock:
        rec = _tries.setdefault(client, {"fails": [], "until": 0, "lockouts": 0})
        if now < rec["until"]:
            raise PermissionError(f"Too many attempts. Try again in {int(rec['until'] - now) + 1} seconds.")
        rec["fails"] = [t for t in rec["fails"] if t > now - WINDOW]
    s = settings()
    if not s.get("enabled") or not verify_password(password or "", s.get("password_hash") or ""):
        with _lock:
            rec["fails"].append(now)
            if len(rec["fails"]) >= MAX_TRIES:
                rec["lockouts"] += 1
                rec["until"] = now + min(3600, WINDOW * 2 ** rec["lockouts"])
                rec["fails"] = []
        raise PermissionError("Wrong password.")
    with _lock:
        _tries.pop(client, None)
    token = secrets.token_urlsafe(32)
    sessions = {k: v for k, v in (s.get("sessions") or {}).items() if v.get("expires", 0) > now}
    sessions[_digest(token)] = {"created": int(now), "expires": int(now + SESSION_DAYS * 86400)}
    _save({"sessions": dict(list(sessions.items())[-20:])})
    return token


def check(token, now=None):
    if not token or not enabled():
        return False
    sess = (settings().get("sessions") or {}).get(_digest(token))
    return bool(sess and sess.get("expires", 0) > (now or time.time()))


def logout(token):
    s = settings()
    sessions = dict(s.get("sessions") or {})
    sessions.pop(_digest(token or ""), None)
    _save({"sessions": sessions})


def cookie_header(token, max_age=SESSION_DAYS * 86400):
    return f"{COOKIE}={token}; Path=/; Max-Age={max_age}; HttpOnly; Secure; SameSite=Strict"


def token_from(cookie_header_value):
    for part in (cookie_header_value or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == COOKIE:
            return v
    return None


def is_remote_host(host):
    return host.endswith(".ts.net")


# ---- Tailscale on this PC -------------------------------------------------------------------

def tailscale(port):
    """What Tailscale on this PC says: installed, signed in, this PC's https name, and whether
    `tailscale serve` already publishes the app's port."""
    exe = shutil.which("tailscale")
    out = {"installed": bool(exe), "signed_in": False, "dns_name": None, "serving": False,
           "command": f"tailscale serve --bg {port}"}
    if not exe:
        return out
    try:
        st = json.loads(subprocess.run([exe, "status", "--json"], capture_output=True, text=True, timeout=5).stdout or "{}")
        me = st.get("Self") or {}
        out["signed_in"] = st.get("BackendState") == "Running"
        out["dns_name"] = (me.get("DNSName") or "").rstrip(".") or None
        sv = subprocess.run([exe, "serve", "status", "--json"], capture_output=True, text=True, timeout=5).stdout
        out["serving"] = f"127.0.0.1:{port}" in (sv or "") or f"localhost:{port}" in (sv or "")
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    if out["dns_name"]:
        out["url"] = f"https://{out['dns_name']}"
    return out


def status(port):
    s = settings()
    now = time.time()
    return {"enabled": bool(s.get("enabled")), "has_password": bool(s.get("password_hash")),
            "sessions": sum(1 for v in (s.get("sessions") or {}).values() if v.get("expires", 0) > now),
            "tailscale": tailscale(port)}
