"""Updates from GitHub. The app checks once a day whether a newer version has been released.
When you say so (Setup, or the addon's Settings tab), it:
  1. downloads the release's update package and its checksum, and checks they match;
  2. unpacks it to data/updates/ (never outside it);
  3. starts the new version on the side, on a throwaway data folder, and only goes on if it
     comes up and reports the new version number;
  4. moves the current app files to data/updates/previous/ and puts the new ones in their place;
  5. installs the new in-game addon into WoW;
  6. restarts into the new version.
Your data/ folder (API key, settings, price history), wow_dir.txt and the bundled Python are
never touched. A copy that runs from a git checkout (a developer copy) is updated with git
instead: it fetches, checks the remote has the new version and is a fast-forward, tries the
remote's code on the side the same way, then merges (never while tracked files have
uncommitted changes, and never a merge that isn't a fast-forward).

Releases come from a public GitHub repository, so no login is needed. Its latest release
carries WoWGold-Finder-<version>-update.zip (the app and the addon, no Python, no price
history) and SHA256SUMS.txt.
"""
import hashlib
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from . import config
from .version import VERSION

REPO = os.environ.get("WOWGOLD_UPDATE_REPO", "Floproast500/wowgold-finder-releases")
API = os.environ.get("WOWGOLD_UPDATE_API", "https://api.github.com").rstrip("/")
CHECK_EVERY = 24 * 3600
ASSET = "WoWGold-Finder-{version}-update.zip"
SUMS = "SHA256SUMS.txt"
TOP = "WoWGold-Finder"                      # the folder inside the package
MAX_DOWNLOAD = 150 * 1024 * 1024
MAX_UNPACKED = 500 * 1024 * 1024
# what an update replaces; never data/, wow_dir.txt, the bundled python/ or snapshot/
ITEMS = ("run.py", "README.md", "START HERE.txt", "WoWGold.sh", "WoWGold.bat", "Install.bat",
         "wowgold", "web", "addon", "installer")
DROPPED = ("private",)                      # shipped by older versions, removed on update
NEEDED = ("run.py", "wowgold/server.py", "wowgold/version.py", "web/index.html", "addon/WoWGoldFinder")
EXECUTABLE = ("run.py", "WoWGold.sh")
GIT_ITEMS = ("run.py", "wowgold", "web", "addon", "installer")  # what a git copy is tried with
TRY_SECONDS = 90
LOCAL_HOSTS = ("127.0.0.1", "localhost")    # plain http only for these (tests)


class UpdateError(Exception):
    pass


def parse(v):
    """'v1.11.0' / '1.11.0' -> (1, 11, 0), or None."""
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", str(v or "").strip())
    return tuple(int(x) for x in m.groups()) if m else None


def newer(a, b=VERSION):
    pa, pb = parse(a), parse(b)
    return bool(pa and pb and pa > pb)


def is_git_checkout(root=None):
    return (Path(root or config.ROOT) / ".git").exists()


# ---- GitHub ------------------------------------------------------------------------------

def _open(url, timeout=30, accept="application/octet-stream"):
    u = urllib.parse.urlparse(url)
    if u.scheme != "https" and not (u.scheme == "http" and u.hostname in LOCAL_HOSTS):
        raise UpdateError(f"Refusing to download over an insecure connection: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": f"WoWGold-Finder/{VERSION}", "Accept": accept})
    r = urllib.request.urlopen(req, timeout=timeout)
    final = urllib.parse.urlparse(r.geturl())
    if final.scheme != "https" and not (final.scheme == "http" and final.hostname in LOCAL_HOSTS):
        r.close()
        raise UpdateError(f"The download was redirected to an insecure address: {r.geturl()}")
    return r


def latest():
    """The newest release: {version, tag, notes, url, published, assets {name: url}}."""
    try:
        with _open(f"{API}/repos/{REPO}/releases/latest", accept="application/vnd.github+json") as r:
            rel = json.loads(r.read(2_000_000))
    except urllib.error.HTTPError as e:
        e.close()
        if e.code == 404:
            raise UpdateError("No release has been published yet.") from None
        raise UpdateError(f"GitHub answered {e.code}.") from None
    except (urllib.error.URLError, OSError) as e:
        raise UpdateError(f"Couldn't reach GitHub ({getattr(e, 'reason', e)}).") from None
    except ValueError:
        raise UpdateError("GitHub sent something that isn't a release.") from None
    ver = parse(rel.get("tag_name"))
    if not ver:
        raise UpdateError(f"The newest release has no version number ({rel.get('tag_name')!r}).")
    assets = {a["name"]: a["browser_download_url"] for a in rel.get("assets") or []
              if isinstance(a, dict) and a.get("name") and a.get("browser_download_url")}
    return {"version": ".".join(map(str, ver)), "tag": rel.get("tag_name"), "notes": (rel.get("body") or "")[:4000],
            "url": rel.get("html_url"), "published": rel.get("published_at"), "assets": assets}


def check(db, force=False, now=None):
    """Look for a newer release at most once a day (or now, when forced). Remembered in kv."""
    now = now or time.time()
    st = db.kv_get("update_check") or {}
    if not force and now - (st.get("checked_at") or 0) < CHECK_EVERY:
        return st
    try:
        rel = latest()
        st = {"checked_at": int(now), "latest": rel["version"], "notes": rel["notes"], "url": rel["url"],
              "published": rel["published"], "error": None}
    except UpdateError as e:
        st = dict(st, checked_at=int(now), error=str(e))
    db.kv_set("update_check", st)
    return st


def status(db, root=None):
    st = db.kv_get("update_check") or {}
    avail = newer(st.get("latest"))
    return {"current": VERSION, "latest": st.get("latest"), "available": avail,
            "notes": st.get("notes") if avail else None, "url": st.get("url"), "checked_at": st.get("checked_at"),
            "error": st.get("error"), "git_checkout": is_git_checkout(root), "result": db.kv_get("update_result")}


def auto_check_allowed():
    """Tests and scratch copies never call GitHub on their own (unless pointed at a fake one)."""
    return not os.environ.get("WOWGOLD_TESTING") or bool(os.environ.get("WOWGOLD_UPDATE_API"))


# ---- download and unpack ------------------------------------------------------------------

def _download(url, dest, limit):
    n = 0
    with _open(url, timeout=60) as r, open(dest, "wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            n += len(chunk)
            if n > limit:
                raise UpdateError(f"The download is larger than expected ({n // 1_000_000} MB so far); stopped.")
            f.write(chunk)
    return dest


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def expected_sum(sums_text, name):
    for line in sums_text.splitlines():
        parts = line.strip().split()
        if len(parts) == 2 and parts[1].lstrip("*") == name and re.fullmatch(r"[0-9a-f]{64}", parts[0].lower()):
            return parts[0].lower()
    raise UpdateError(f"{SUMS} has no checksum for {name}.")


def unpack(zpath, dest):
    """Unpack the package into dest, refusing anything that would land outside it."""
    with zipfile.ZipFile(zpath) as zf:
        infos = zf.infolist()
        if sum(i.file_size for i in infos) > MAX_UNPACKED:
            raise UpdateError("The package unpacks to more than expected; stopped.")
        for i in infos:
            name = i.filename.replace("\\", "/")
            parts = [p for p in name.split("/") if p]
            if (name.startswith("/") or ":" in name or ".." in parts or not parts or parts[0] != TOP
                    or (i.external_attr >> 16) & 0o170000 == 0o120000):  # absolute, other drive, ../, symlink
                raise UpdateError(f"The package has an unexpected file ({i.filename}); nothing was changed.")
        zf.extractall(dest)
    root = Path(dest) / TOP
    for f in EXECUTABLE:
        if (root / f).exists() and os.name != "nt":
            os.chmod(root / f, 0o755)
    return root


# ---- try it, then swap it in -----------------------------------------------------------------

def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _ping(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=2) as r:
            return json.loads(r.read())
    except (OSError, ValueError):
        return None


def try_new(new_root, version, scratch, timeout=TRY_SECONDS):
    """Start the new version on the side (a throwaway data folder, its own port, test mode so it
    never touches your background switch, WoW or Blizzard) and wait until it answers with the
    new version number. Raises UpdateError with the end of its log if it doesn't."""
    tmp = Path(tempfile.mkdtemp(prefix="try-", dir=scratch))
    port = _free_port()
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("WOWGOLD_") and k not in ("BLIZZARD_CLIENT_ID", "BLIZZARD_CLIENT_SECRET")}
    env.update(WOWGOLD_TESTING="1", WOWGOLD_DATA_DIR=str(tmp / "data"), WOWGOLD_CONFIG=str(tmp / "data" / "config.json"),
               WOWGOLD_PORT=str(port), WOWGOLD_REFRESH_MINUTES="0", WOWGOLD_FOREVERDB_URL="",
               WOWGOLD_WOW_DIR=str(tmp / "no-wow"), WOWGOLD_SERVICE_NAME="wowgold-finder-update-check",
               WOWGOLD_SYSTEMCTL=str(tmp / "no-systemctl"), XDG_CONFIG_HOME=str(tmp / "xdg"))
    log = open(tmp / "try.log", "wb")
    p = subprocess.Popen([sys.executable, str(Path(new_root) / "run.py"), "--no-browser", "--port", str(port)],
                         cwd=str(new_root), env=env, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
    try:
        t0 = time.time()
        while time.time() - t0 < timeout:
            got = _ping(port)
            if got and got.get("app") == "wowgold":
                if got.get("version") != version:
                    raise UpdateError(f"The new package says it is version {got.get('version')}, not {version}; "
                                      "nothing was changed.")
                return True
            if p.poll() is not None:
                break
            time.sleep(0.5)
        log.flush()
        tail = (tmp / "try.log").read_text(errors="replace")[-800:].strip()
        raise UpdateError(f"Version {version} didn't start, so nothing was changed." + (f" Its log ends: {tail}" if tail else ""))
    finally:
        p.kill()
        p.wait()
        log.close()


def addon_files(folder):
    d = Path(folder) / "WoWGoldFinder"
    return {f.name for f in d.iterdir() if f.is_file()} if d.is_dir() else set()


def swap(root, new_root, backup):
    """Move the current app files to backup and the new ones into root. If anything goes
    wrong half way, the old files are put back."""
    root, new_root, backup = Path(root), Path(new_root), Path(backup)
    shutil.rmtree(backup, ignore_errors=True)
    backup.mkdir(parents=True)
    moved_out, moved_in = [], []
    try:
        for name in ITEMS + DROPPED:
            cur = root / name
            if cur.exists() or cur.is_symlink():
                shutil.move(str(cur), str(backup / name))
                moved_out.append(name)
        for name in ITEMS:
            if (new_root / name).exists():
                shutil.move(str(new_root / name), str(root / name))
                moved_in.append(name)
    except Exception:
        for name in moved_in:
            dest = root / name
            if dest.is_dir() and not dest.is_symlink():
                shutil.rmtree(dest, ignore_errors=True)
            else:
                dest.unlink(missing_ok=True)
        for name in moved_out:
            shutil.move(str(backup / name), str(root / name))
        raise


def _git(root, *args, timeout=120, check=True, binary=False):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")  # never wait for a password nobody can type
    try:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, timeout=timeout, env=env, text=not binary)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise UpdateError(f"git {args[0]} didn't run ({e}); nothing was changed.") from None
    if check and r.returncode != 0:
        err = (r.stderr if not binary else r.stderr.decode(errors="replace")).strip().splitlines()
        raise UpdateError(f"git {args[0]} failed ({err[-1] if err else r.returncode}); nothing was changed.")
    return r


def _untar(data, dest):
    """Unpack git archive's tar into dest, refusing anything that would land outside it."""
    with tarfile.open(fileobj=io.BytesIO(data)) as tf:
        members = tf.getmembers()
        for m in members:
            parts = [x for x in m.name.replace("\\", "/").split("/") if x]
            if m.name.startswith("/") or ".." in parts or m.issym() or m.islnk():
                raise UpdateError(f"git sent an unexpected file ({m.name}); nothing was changed.")
        tf.extractall(dest, members=[m for m in members if m.isfile() or m.isdir()])


def _install_package(root, data_dir, rel, progress):
    """The release's update zip: download, check, unpack, try, swap. -> added addon files."""
    name = ASSET.format(version=rel["version"])
    if name not in rel["assets"] or SUMS not in rel["assets"]:
        raise UpdateError(f"Release {rel['version']} has no {name} or {SUMS} yet; try again later.")
    updates = data_dir / "updates"
    work = updates / rel["version"]
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        progress(f"Downloading version {rel['version']}")
        sums = _download(rel["assets"][SUMS], work / SUMS, 1_000_000).read_text(errors="replace")
        want = expected_sum(sums, name)
        z = _download(rel["assets"][name], work / name, MAX_DOWNLOAD)
        progress("Checking the download")
        got = _sha256(z)
        if got != want:
            raise UpdateError(f"The download is damaged (checksum {got[:12]}… instead of {want[:12]}…); nothing was changed.")
        new_root = unpack(z, work / "stage")
        missing = [n for n in NEEDED if not (new_root / n).exists()]
        if missing:
            raise UpdateError(f"The package is incomplete (no {', '.join(missing)}); nothing was changed.")
        progress(f"Trying version {rel['version']} before switching")
        try_new(new_root, rel["version"], work)
        progress("Installing")
        added = addon_files(new_root / "addon") - addon_files(root / "addon")
        swap(root, new_root, updates / "previous")
        return rel["version"], added
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _install_git(root, data_dir, rel, progress):
    """A git checkout: fast-forward to the remote, after trying the remote's code on the side.
    -> (version, added addon files)."""
    progress("Checking your git copy")
    if _git(root, "status", "--porcelain", "--untracked-files=no").stdout.strip():
        raise UpdateError("This copy runs from git and has changes that aren't committed: commit or stash them, "
                          "then update. Nothing was changed.")
    if _git(root, "rev-parse", "--abbrev-ref", "@{upstream}", check=False).returncode != 0:
        raise UpdateError("This git copy's branch doesn't follow a remote branch, so there's nothing to update "
                          "from. Nothing was changed.")
    progress("Fetching from git")
    _git(root, "fetch", "--quiet", timeout=300)
    m = re.search(r'^VERSION = "([^"]+)"', _git(root, "show", "@{upstream}:wowgold/version.py", check=False).stdout or "", re.M)
    version = m.group(1) if m else None
    if not newer(version):
        raise UpdateError(f"Version {rel['version']} is out, but your git remote has {version or 'no version'}; "
                          "nothing was changed.")
    if _git(root, "merge-base", "--is-ancestor", "HEAD", "@{upstream}", check=False).returncode != 0:
        raise UpdateError("This git copy has commits the remote doesn't, so it can't simply move forward: merge "
                          "by hand. Nothing was changed.")
    work = data_dir / "updates" / version
    shutil.rmtree(work, ignore_errors=True)
    (work / "stage").mkdir(parents=True)
    try:
        _untar(_git(root, "archive", "--format=tar", "@{upstream}", *GIT_ITEMS, binary=True).stdout, work / "stage")
        progress(f"Trying version {version} before switching")
        try_new(work / "stage", version, work)
        progress("Installing")
        added = addon_files(work / "stage" / "addon") - addon_files(root / "addon")
        _git(root, "merge", "--ff-only", "--quiet", "@{upstream}")
        return version, added
    finally:
        shutil.rmtree(work, ignore_errors=True)


def install(db, progress=lambda msg: None, root=None, data_dir=None, wow_root=None):
    """Download, check, try and install the newest release (with git for a git checkout).
    -> result (also kept in kv 'update_result'); the caller restarts the app afterwards."""
    root = Path(root or config.ROOT)
    data_dir = Path(data_dir or config.DATA_DIR)
    git = is_git_checkout(root)
    progress("Looking for the newest version")
    rel = latest()
    if not newer(rel["version"]):
        raise UpdateError(f"You already have the newest version ({VERSION}).")
    version, added = (_install_git if git else _install_package)(root, data_dir, rel, progress)
    addon_state = "not installed"
    if wow_root:
        from . import addon  # noqa: PLC0415 - the module reads the app folder when imported
        try:
            addon.install_files(wow_root, root / "addon" / "WoWGoldFinder")
            addon_state = "restart" if added else "reload"
        except OSError as e:
            addon_state = f"failed: {e}"
    result = {"from": VERSION, "to": version, "ts": int(time.time()), "addon": addon_state,
              "addon_new_files": sorted(added), "notes": rel["notes"], "via": "git" if git else "package"}
    db.kv_set("update_result", result)
    return result
