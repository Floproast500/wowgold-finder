"""Where Battle.net says it installed World of Warcraft: its own install records.

  product.db         C:\\ProgramData\\Battle.net\\Agent\\product.db: the Battle.net agent's list of
                     installed games (a protobuf message: per product its uid, product code and
                     install folder)
  Battle.net.config  %APPDATA%\\Battle.net\\Battle.net.config (JSON): the default install folder

Both are read defensively: a missing, locked, truncated or unexpected file gives no folders, never
an error. Every folder found is only a candidate; the caller still checks it holds WoW: Forever.
Under Wine/Proton (Linux) the same files sit inside the prefix (drive_c), and their C:\\ paths are
mapped back into it.
"""
import json
import os
import re
import sys
from pathlib import Path

MAX_BYTES = 8 * 1024 * 1024  # product.db is a few KB; anything this big isn't it
MAX_DEPTH = 8                # nested messages followed this deep
_WIN_PATH = re.compile(r"^([A-Za-z]):[\\/]*(.*)$")
_FOREVER = ("forever", "wowf")


# ---- protobuf wire format (no schema needed) ----------------------------------------------

def _varint(buf, i):
    shift = value = 0
    while True:
        if i >= len(buf) or shift > 63:
            raise ValueError("bad varint")
        b = buf[i]
        i += 1
        value |= (b & 0x7F) << shift
        if not b & 0x80:
            return value, i
        shift += 7


def _fields(buf, partial=False):
    """[(field number, wire type, value)] of one message. A malformed message raises ValueError,
    or with partial=True ends at the first bad byte (a truncated file keeps what came before)."""
    out, i, n = [], 0, len(buf)
    while i < n:
        try:
            key, j = _varint(buf, i)
            num, wt = key >> 3, key & 7
            if num == 0:
                raise ValueError("field 0")
            if wt == 0:
                v, j = _varint(buf, j)
            elif wt in (1, 5):
                size = 8 if wt == 1 else 4
                if j + size > n:
                    raise ValueError("short fixed field")
                v, j = buf[j:j + size], j + size
            elif wt == 2:
                size, j = _varint(buf, j)
                if j + size > n:
                    raise ValueError("short field")
                v, j = buf[j:j + size], j + size
            else:
                raise ValueError(f"wire type {wt}")
        except ValueError:
            if partial:
                break
            raise
        out.append((num, wt, v))
        i = j
    return out


def _text(b):
    """The bytes as text if they look like a name or a path, else None."""
    try:
        s = b.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return s if s and s.isprintable() else None


def _strings(buf, depth=0):
    """Every text value inside a message, nested messages included."""
    out = []
    try:
        fields = _fields(buf)
    except ValueError:
        return out
    for _num, wt, v in fields:
        if wt != 2:
            continue
        s = _text(v)
        if s is not None:
            out.append(s)
        elif depth < MAX_DEPTH:
            out += _strings(v, depth + 1)
    return out


def _looks_like_path(s):
    return bool(_WIN_PATH.match(s)) or (s.startswith("/") and len(s) > 1)


def _score(texts):
    low = " ".join(texts).lower()
    if any(w in low for w in _FOREVER):
        return 2
    return 1 if "wow" in low or "world of warcraft" in low else 0


def product_paths(data):
    """(install folder, score) from product.db's bytes: 2 for WoW: Forever's own entry, 1 for
    another WoW flavour (they share one World of Warcraft folder), 0 for other games. Best first."""
    found = {}
    try:
        top = _fields(bytes(data), partial=True)
    except (TypeError, ValueError):
        top = []
    for _num, wt, v in top:
        if wt != 2:
            continue
        s = _text(v)
        texts = [s] if s is not None else _strings(v)
        score = _score(texts)
        for s in texts:
            if _looks_like_path(s):
                sc = 2 if "_forever_" in s.lower() else score
                found[s] = max(found.get(s, -1), sc)
    return sorted(found.items(), key=lambda kv: -kv[1])


def config_paths(text):
    """(folder, score) from Battle.net.config's JSON: install folders it names (the default
    install folder, and any game's own). Best first."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return []
    found = {}

    def walk(node, trail):
        if isinstance(node, dict):
            for k, v in list(node.items())[:2000]:
                walk(v, trail + [str(k)])
        elif isinstance(node, list):
            for v in node[:2000]:
                walk(v, trail)
        elif isinstance(node, str) and trail and _looks_like_path(node):
            key = trail[-1].lower()
            if "path" in key or "install" in key or "dir" in key or "folder" in key:
                score = 2 if any(w in " ".join(trail).lower() for w in _FOREVER) or "_forever_" in node.lower() else 0
                found[node] = max(found.get(node, -1), score)

    walk(data, [])
    return sorted(found.items(), key=lambda kv: -kv[1])


# ---- from a recorded folder to a _forever_ folder on this computer ---------------------------

def host_path(s, drive_c=None):
    """A path from Battle.net's records as a path on this computer, or None. On Windows it's the
    path itself; under Wine, C:\\... is inside the prefix's drive_c and other drive letters go
    through the prefix's dosdevices links."""
    m = _WIN_PATH.match(s)
    if sys.platform == "win32":
        return Path(s)
    if not m:
        return Path(s) if s.startswith("/") else None
    if drive_c is None:
        return None
    letter, rest = m.group(1).lower(), [p for p in re.split(r"[\\/]+", m.group(2)) if p]
    base = Path(drive_c) if letter == "c" else Path(drive_c).parent / "dosdevices" / f"{letter}:"
    return base.joinpath(*rest)


def forever_dirs(folder):
    """The _forever_ folders a recorded install folder can mean: the folder itself, the World of
    Warcraft folder it is (or holds), or a sibling of another flavour's folder (_retail_)."""
    folder = Path(folder)
    out = []
    for cand in (folder, folder / "_forever_", folder / "World of Warcraft" / "_forever_", folder.parent / "_forever_"):
        try:
            if cand.name == "_forever_" and cand.is_dir() and cand not in out:
                out.append(cand)
        except OSError:
            continue
    return out


def _read(path, binary):
    try:
        p = Path(path)
        if not p.is_file() or p.stat().st_size > MAX_BYTES:
            return None
        return p.read_bytes() if binary else p.read_text(encoding="utf-8-sig", errors="replace")
    except (OSError, ValueError):
        return None


def default_files(drive_c=None):
    """(product.db, [Battle.net.config files]) where Battle.net keeps them: on Windows, or inside
    a Wine prefix's drive_c."""
    if drive_c is not None:
        d = Path(drive_c)
        configs = []
        for pattern in ("users/*/AppData/Roaming/Battle.net/Battle.net.config",
                        "users/*/Application Data/Battle.net/Battle.net.config"):
            try:
                configs += sorted(d.glob(pattern))
            except OSError:
                pass
        return d / "ProgramData" / "Battle.net" / "Agent" / "product.db", configs
    if sys.platform != "win32":
        return None, []
    data = Path(os.environ.get("ProgramData") or os.environ.get("ALLUSERSPROFILE") or r"C:\ProgramData")
    roaming = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    return data / "Battle.net" / "Agent" / "product.db", [roaming / "Battle.net" / "Battle.net.config"]


def install_dirs(product_db=None, config_files=None, drive_c=None):
    """WoW: Forever folders Battle.net's records point at, best first. product_db and
    config_files default to where Battle.net keeps them (on Windows, or in drive_c under Wine).
    Never raises."""
    try:
        default_db, default_configs = default_files(drive_c)
        product_db = default_db if product_db is None else product_db
        config_files = default_configs if config_files is None else config_files
        ranked = []
        data = _read(product_db, True) if product_db else None
        if data:
            ranked += product_paths(data)
        for f in config_files or ():
            text = _read(f, False)
            if text:
                ranked += config_paths(text)
        ranked.sort(key=lambda kv: -kv[1])
        out = []
        for s, _score in ranked:
            folder = host_path(s, drive_c)
            if folder is None:
                continue
            for d in forever_dirs(folder):
                if d not in out:
                    out.append(d)
        return out
    except Exception:  # noqa: BLE001 - a record we can't read just finds nothing
        return []
