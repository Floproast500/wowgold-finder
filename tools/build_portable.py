"""Build portable, self-contained packages (like Path of Building): unzip and run.

    python3 tools/build_portable.py              # all targets
    python3 tools/build_portable.py --only linux

Produces in dist/:
  WoWGold-Finder-<ver>-windows-installer.zip  official Python "embeddable" build + Install.bat
                                              (installs) / WoWGold.bat (runs it from the folder)
  WoWGold-Finder-<ver>-linux-installer.run    self-extracting installer (the tar.gz below)
  WoWGold-Finder-<ver>-linux-x64.tar.gz       python-build-standalone + WoWGold.sh (portable)
  WoWGold-Finder-<ver>-source.zip             no Python inside; needs Python 3.9+ installed
  WoWGold-Finder-<ver>-update.zip             what the in-app updater installs: the app and the addon
                                              (no Python, no bundled price history)

The installer and the app's first start download the past 7 days of shared prices (wowgold/feed.py).
For a first start without internet, the packages carry the newest daily file of the shared prices
(snapshot/feed/); when GitHub can't be reached while building, the older snapshot/ ships instead.
  SHA256SUMS.txt                              checksums of all of the above (the updater checks them)

Can be run on Linux or Windows; nothing is compiled. Downloads are cached in dist/.cache.
The user's data/ folder (API key, price history) is never included.
"""
import argparse
import hashlib
import shutil
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from wowgold.server import VERSION  # noqa: E402

PY_VERSION = "3.14.10"
PBS_TAG = "20261124"  # python-build-standalone release containing PY_VERSION
WIN_URL = f"https://www.python.org/ftp/python/{PY_VERSION}/python-{PY_VERSION}-embed-amd64.zip"
PBS_BASE = f"https://github.com/astral-sh/python-build-standalone/releases/download/{PBS_TAG}"
LINUX_ASSET = f"cpython-{PY_VERSION}+{PBS_TAG}-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz"

APP_FILES = ["run.py", "README.md", "START HERE.txt", "WoWGold.bat", "WoWGold.sh", "Install.bat"]
APP_DIRS = ["wowgold", "web", "addon", "installer", "snapshot"]  # snapshot: dated price history
TOP = "WoWGold-Finder"
# Parts of the Linux runtime the app never uses: the test suite, Tk GUI toolkit, IDLE,
# pip bootstrap, C headers and static libs for building extensions, man pages.
STDLIB_PRUNE = ("test/", "idlelib/", "tkinter/", "turtledemo/", "ensurepip/", "lib2to3/",
                "pydoc_data/", "unittest/test/", "lib-dynload/_tkinter", "config-")
RUNTIME_PRUNE = ("python/include/", "python/share/", "python/lib/tcl", "python/lib/tk",
                 "python/lib/itcl", "python/lib/thread", "python/lib/libtcl", "python/lib/libtk",
                 "python/lib/pkgconfig/")


def _pruned(name):
    if name.startswith(RUNTIME_PRUNE):
        return True
    marker = "/lib/python3."
    if marker in name:
        rest = name.split(marker, 1)[1].split("/", 1)  # ["14", "test/..."]
        return len(rest) == 2 and rest[1].startswith(STDLIB_PRUNE)
    return False


def download(url, cache):
    cache.mkdir(parents=True, exist_ok=True)
    dest = cache / url.rsplit("/", 1)[1]
    if not dest.exists():
        print(f"  downloading {url}")
        req = urllib.request.Request(url, headers={"User-Agent": "wowgold-build"})
        with urllib.request.urlopen(req, timeout=300) as r, open(dest.with_suffix(".part"), "wb") as f:
            shutil.copyfileobj(r, f)
        dest.with_suffix(".part").replace(dest)
    return dest


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


FEED_BASES = []  # [(path, "snapshot/feed/<name>")]: set by main() when GitHub could be reached


class _NoCache:
    """feed.list_files keeps the listing's ETag in the app's database; a build has none."""
    def kv_get(self, key):
        return None

    def kv_set(self, key, value):
        pass


def feed_bases(cache):
    """The newest daily file of each shared ruleset, for a first start without internet. -> [(path,
    relative path)], or [] when GitHub can't be reached (the older snapshot/ ships instead)."""
    from wowgold import feed
    try:
        newest = {}
        for a in feed.list_files(_NoCache()):
            kind, region, ruleset, ts = feed.parse(a["name"])
            if kind == "base" and ts > newest.get((region, ruleset), (0, None))[0]:
                newest[(region, ruleset)] = (ts, a)
        out = []
        for _ts, a in newest.values():
            dest = cache / "feed" / a["name"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.exists() or (a.get("sha256") and sha256(dest) != a["sha256"]):
                print(f"  downloading {a['name']}")
                feed.download(a, dest.with_suffix(".part"), feed.MAX_BASE_FILE).replace(dest)
            out.append((dest, f"snapshot/feed/{a['name']}"))
        return out
    except feed.FeedError as e:
        print(f"  the shared prices can't be reached ({e}): shipping snapshot/ instead")
        return []


def app_files():
    """(source path, relative path) for every file that ships."""
    out = [(ROOT / f, f) for f in APP_FILES]
    for d in APP_DIRS:
        for p in sorted((ROOT / d).rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts and p.suffix not in (".pyc", ".tmp"):
                rel = p.relative_to(ROOT).as_posix()
                if FEED_BASES and rel.startswith("snapshot/"):
                    continue  # the shared prices' daily file replaces the older copy
                out.append((p, rel))
    return out + FEED_BASES


def build_windows(dist, cache):
    print("Windows x64")
    embed = download(WIN_URL, cache)
    print(f"  python {PY_VERSION} embeddable sha256 {sha256(embed)}")
    out = dist / f"WoWGold-Finder-{VERSION}-windows-installer.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for src, rel in app_files():
            if rel in ("WoWGold.sh", "installer/linux-run-header.sh"):
                continue
            z.write(src, f"{TOP}/{rel}")
        with zipfile.ZipFile(embed) as ez:
            for info in ez.infolist():
                if info.is_dir() or ".." in info.filename or info.filename.startswith("/"):
                    continue
                data = ez.read(info)
                if info.filename.endswith("._pth"):
                    # let the embedded interpreter import the app package from the parent folder
                    data = data.replace(b"\r\n", b"\n").rstrip(b"\n") + b"\n..\n"
                    data = data.replace(b"\n", b"\r\n")
                z.writestr(f"{TOP}/python/{info.filename}", data)
    print(f"  -> {out.name} ({out.stat().st_size / 1e6:.1f} MB)")


def build_linux(dist, cache):
    print("Linux x64")
    sums = download(f"{PBS_BASE}/SHA256SUMS", cache).read_text()
    archive = download(f"{PBS_BASE}/{LINUX_ASSET}", cache)
    expected = next((ln.split()[0] for ln in sums.splitlines() if ln.strip().endswith(LINUX_ASSET)), None)
    actual = sha256(archive)
    if expected != actual:
        archive.unlink()
        sys.exit(f"  checksum mismatch for {LINUX_ASSET}: expected {expected}, got {actual}")
    print(f"  python {PY_VERSION} standalone sha256 verified")

    out = dist / f"WoWGold-Finder-{VERSION}-linux-x64.tar.gz"
    with tarfile.open(out, "w:gz", compresslevel=9) as tz:
        for src, rel in app_files():
            if rel in ("WoWGold.bat", "Install.bat", "installer/linux-run-header.sh"):
                continue
            info = tz.gettarinfo(str(src), f"{TOP}/{rel}")
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.mode = 0o755 if rel in ("WoWGold.sh", "run.py") else 0o644
            with open(src, "rb") as f:
                tz.addfile(info, f)
        with tarfile.open(archive, "r:gz") as src_tar:
            for m in src_tar.getmembers():
                name = m.name
                if not name.startswith("python/") or ".." in Path(name).parts or _pruned(name):
                    continue
                m.name = f"{TOP}/{name}"
                m.uid = m.gid = 0
                m.uname = m.gname = ""
                if m.issym() or m.islnk():
                    if m.linkname.startswith("/") or ".." in Path(m.linkname).parts[:-1]:
                        continue
                    if m.islnk():
                        m.linkname = f"{TOP}/{m.linkname}"
                    tz.addfile(m)
                elif m.isdir():
                    tz.addfile(m)
                elif m.isfile():
                    tz.addfile(m, src_tar.extractfile(m))
    print(f"  -> {out.name} ({out.stat().st_size / 1e6:.1f} MB)")
    # the installer: a shell script with the same archive appended
    run = dist / f"WoWGold-Finder-{VERSION}-linux-installer.run"
    header = (ROOT / "installer" / "linux-run-header.sh").read_bytes().replace(b"\r\n", b"\n")
    if not header.endswith(b"__WOWGOLD_PAYLOAD__\n"):
        sys.exit("installer/linux-run-header.sh must end with the __WOWGOLD_PAYLOAD__ line")
    run.write_bytes(header + out.read_bytes())
    run.chmod(0o755)
    print(f"  -> {run.name} ({run.stat().st_size / 1e6:.1f} MB)")


UPDATE_SKIP = ("snapshot",)  # an update never brings price history: you have your own


def build_update(dist):
    """The package the app's updater downloads (wowgold/updater.py): the same top folder as
    the others, without Python and without the bundled price history."""
    print("Update package (for the in-app updater)")
    out = dist / f"WoWGold-Finder-{VERSION}-update.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for src, rel in app_files():
            if rel.split("/", 1)[0] in UPDATE_SKIP:
                continue
            info = zipfile.ZipInfo.from_file(src, f"{TOP}/{rel}")
            info.compress_type = zipfile.ZIP_DEFLATED
            if rel in ("WoWGold.sh", "run.py"):
                info.external_attr = (0o100755 & 0xFFFF) << 16
            z.writestr(info, src.read_bytes())
    print(f"  -> {out.name} ({out.stat().st_size / 1e6:.2f} MB)")
    return out


def write_sums(dist):
    """SHA256SUMS.txt for this version's packages (sha256sum format)."""
    lines = [f"{sha256(f)}  {f.name}" for f in sorted(dist.glob(f"WoWGold-Finder-{VERSION}-*")) if f.is_file()]
    (dist / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n")
    print(f"  -> SHA256SUMS.txt ({len(lines)} packages)")


def build_source(dist):
    print("Source (needs Python 3.9+)")
    out = dist / f"WoWGold-Finder-{VERSION}-source.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for src, rel in app_files():
            info = zipfile.ZipInfo.from_file(src, f"{TOP}/{rel}")
            info.compress_type = zipfile.ZIP_DEFLATED
            if rel in ("WoWGold.sh", "run.py"):
                info.external_attr = (0o100755 & 0xFFFF) << 16
            z.writestr(info, src.read_bytes())
    print(f"  -> {out.name} ({out.stat().st_size / 1e6:.2f} MB)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["windows", "linux", "source", "update"], action="append")
    ap.add_argument("--dist", default=str(ROOT / "dist"))
    args = ap.parse_args()
    targets = args.only or ["windows", "linux", "source", "update"]
    dist = Path(args.dist)
    dist.mkdir(parents=True, exist_ok=True)
    cache = dist / ".cache"
    print(f"WoW Gold Finder {VERSION}")
    if "windows" in targets or "linux" in targets or "source" in targets:
        print("Shared prices (for a first start without internet)")
        FEED_BASES[:] = feed_bases(cache)
    if "windows" in targets:
        build_windows(dist, cache)
    if "linux" in targets:
        build_linux(dist, cache)
    if "source" in targets:
        build_source(dist)
    if "update" in targets:
        build_update(dist)
    write_sums(dist)


if __name__ == "__main__":
    main()
