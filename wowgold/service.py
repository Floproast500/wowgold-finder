"""Background price collection: start the app silently whenever the user logs in.

Linux:   a systemd *user* service (~/.config/systemd/user/), or an XDG autostart entry
         (~/.config/autostart/) on systems without systemd.
Windows: an entry under HKCU\\...\\CurrentVersion\\Run that starts pythonw (no window,
         no admin rights needed).

The background copy is the normal app server started with --background: it serves the UI
on the usual port and refreshes auction data on its own schedule. If another copy already
owns the port (e.g. you opened the app by hand), it waits and takes over when that closes.
"""
import functools
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import config

REAL_SERVICE = "wowgold-finder"
SERVICE = os.environ.get("WOWGOLD_SERVICE_NAME", REAL_SERVICE)  # overridable for tests
WIN_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
WIN_VALUE = "WoW Gold Finder" if SERVICE == "wowgold-finder" else SERVICE
PASS_ENV = ("WOWGOLD_DATA_DIR", "WOWGOLD_PORT", "WOWGOLD_REFRESH_MINUTES", "WOWGOLD_CONFIG",
            "WOWGOLD_API_BASE", "WOWGOLD_OAUTH_URL", "WOWGOLD_WAGO_BASE")


def hands_off():
    """True for a test or scratch copy of the app (WOWGOLD_TESTING) that would otherwise reach
    your real startup entry: it must never rewrite, enable or disable it. Tests use a test
    service name, or a fake systemctl plus their own config folder, instead."""
    if not os.environ.get("WOWGOLD_TESTING") or SERVICE != REAL_SERVICE:
        return False
    if os.name == "nt":
        return True  # the Run key's value name is the service name
    return not (os.environ.get("WOWGOLD_SYSTEMCTL") and os.environ.get("XDG_CONFIG_HOME"))


def _config_home():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def _python():
    exe = Path(sys.executable)
    if os.name == "nt":
        pyw = exe.with_name("pythonw.exe")  # no console window
        return str(pyw if pyw.exists() else exe)
    return str(exe)


def command():
    return [_python(), str(config.ROOT / "run.py"), "--background"]


def _env():
    return {k: os.environ[k] for k in PASS_ENV if os.environ.get(k)}


def _systemctl(*args):
    exe = os.environ.get("WOWGOLD_SYSTEMCTL") or shutil.which("systemctl")
    return subprocess.run([exe, "--user", *args], capture_output=True, text=True, timeout=30)


@functools.lru_cache(maxsize=1)
def method():
    if os.name == "nt":
        return "windows-startup"
    if sys.platform.startswith("linux"):
        try:
            if _systemctl("show-environment").returncode == 0:
                return "systemd"
        except (OSError, subprocess.SubprocessError, TypeError):
            pass
        return "xdg-autostart"
    return None


# ---- systemd --------------------------------------------------------------------------

def _unit_path():
    return _config_home() / "systemd" / "user" / f"{SERVICE}.service"


def _q(s):
    """Quote one ExecStart/Environment argument for systemd ("%" must be doubled)."""
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"'


def _path(s):
    """WorkingDirectory takes a bare path (quotes would be taken literally)."""
    return str(s).replace("%", "%%")


def _unit_text():
    env = "".join(f"Environment={_q(f'{k}={v}')}\n" for k, v in _env().items())
    return (
        "[Unit]\n"
        "Description=WoW Gold Finder - background auction price collector\n\n"
        "[Service]\n"
        "Type=simple\n"
        f"WorkingDirectory={_path(config.ROOT)}\n"
        f"ExecStart={' '.join(_q(c) for c in command())}\n"
        f"{env}"
        "Restart=on-failure\n"
        "RestartSec=60\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def _systemd_enabled():
    r = _systemctl("is-enabled", f"{SERVICE}.service")
    return r.stdout.strip() == "enabled"


def _systemd_enable():
    path = _unit_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_unit_text())
    _systemctl("daemon-reload")
    r = _systemctl("enable", "--now", f"{SERVICE}.service")
    if r.returncode != 0:
        raise RuntimeError(f"systemctl enable failed: {(r.stderr or r.stdout).strip()}")


def _systemd_disable():
    # no --now: if this very process is the service, stopping it would cut off the page
    # the user is looking at. It stops at log out; the waiting copy exits by itself.
    _systemctl("disable", f"{SERVICE}.service")
    _unit_path().unlink(missing_ok=True)
    _systemctl("daemon-reload")


# ---- XDG autostart ----------------------------------------------------------------------

def _desktop_path():
    return _config_home() / "autostart" / f"{SERVICE}.desktop"


def _desktop_text():
    env = _env()
    exec_ = " ".join(_q(c) for c in command())
    if env:
        exec_ = "env " + " ".join(_q(f"{k}={v}") for k, v in env.items()) + " " + exec_
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=WoW Gold Finder (background price collector)\n"
        f"Exec={exec_}\n"
        f"Path={config.ROOT}\n"
        "NoDisplay=true\n"
        "X-GNOME-Autostart-enabled=true\n"
    )


# ---- Windows ------------------------------------------------------------------------------

def _win_cmdline():
    return subprocess.list2cmdline(command())


def _win_get():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, WIN_RUN_KEY) as k:
            return winreg.QueryValueEx(k, WIN_VALUE)[0]
    except OSError:
        return None


def _win_set(value):
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, WIN_RUN_KEY) as k:
        if value is None:
            try:
                winreg.DeleteValue(k, WIN_VALUE)
            except OSError:
                pass
        else:
            winreg.SetValueEx(k, WIN_VALUE, 0, winreg.REG_SZ, value)


def _spawn_detached():
    """Start the background copy now (it waits if this copy owns the port)."""
    env = {**os.environ, **_env()}
    if os.name == "nt":
        flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        subprocess.Popen(command(), cwd=str(config.ROOT), env=env, creationflags=flags, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        subprocess.Popen(command(), cwd=str(config.ROOT), env=env, start_new_session=True, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ---- public API ---------------------------------------------------------------------------

def status():
    m = method()
    out = {"supported": m is not None, "method": m, "enabled": False, "path_ok": True,
           "running_here": config.BACKGROUND}
    try:
        if m == "systemd":
            out["enabled"] = _systemd_enabled()
            if out["enabled"] and _unit_path().exists():
                out["path_ok"] = _unit_path().read_text() == _unit_text()
        elif m == "xdg-autostart":
            p = _desktop_path()
            out["enabled"] = p.exists()
            out["path_ok"] = not p.exists() or p.read_text() == _desktop_text()
        elif m == "windows-startup":
            v = _win_get()
            out["enabled"] = v is not None
            out["path_ok"] = v is None or v == _win_cmdline()
    except Exception as e:  # noqa: BLE001 - reported in the UI
        out["error"] = str(e)
    return out


def enable():
    if hands_off():
        raise RuntimeError("This is a test copy of the app: it won't change your real background switch.")
    m = method()
    if m == "systemd":
        _systemd_enable()
    elif m == "xdg-autostart":
        p = _desktop_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(_desktop_text())
        if not config.BACKGROUND:
            _spawn_detached()
    elif m == "windows-startup":
        _win_set(_win_cmdline())
        if not config.BACKGROUND:
            _spawn_detached()
    else:
        raise RuntimeError("Background collection isn't supported on this operating system yet.")
    return status()


def disable():
    if hands_off():
        raise RuntimeError("This is a test copy of the app: it won't change your real background switch.")
    m = method()
    if m == "systemd":
        _systemd_disable()
    elif m == "xdg-autostart":
        _desktop_path().unlink(missing_ok=True)
    elif m == "windows-startup":
        _win_set(None)
    return status()


def _entry_root(m):
    """The app folder the current startup entry starts, or None if it can't be read."""
    try:
        if m == "systemd":
            text, prefix = _unit_path().read_text(), "WorkingDirectory="
        elif m == "xdg-autostart":
            text, prefix = _desktop_path().read_text(), "Path="
        elif m == "windows-startup":
            hit = re.search(r'"?([^"]*?)[\\/]run\.py"?', _win_get() or "")
            return Path(hit.group(1)) if hit else None
        else:
            return None
    except OSError:
        return None
    for line in text.splitlines():
        if line.startswith(prefix):
            return Path(line[len(prefix):].strip().replace("%%", "%"))
    return None


def _entry_moved(m):
    """True only when the folder the startup entry points at no longer holds the app: it
    was moved or deleted. Another copy that is still there (a second download, a test or
    demo copy, a checkout) owns the entry, and its settings must not be replaced."""
    root = _entry_root(m)
    if root is None:
        return False
    try:
        if root.resolve() == config.ROOT.resolve():
            return False  # the entry is ours; only its settings differ: leave them
    except OSError:
        pass
    return not (root / "run.py").exists()


def repair():
    """The app folder is portable: if it moved since the switch was turned on, point the
    startup entry at the new location. Only then: a copy started from somewhere else while
    the entry's folder still exists (a demo, a test, a second download) never takes it over,
    or its settings (data folder, port, fake servers) would replace yours."""
    if hands_off():
        return
    try:
        st = status()
        if st["enabled"] and not st["path_ok"] and _entry_moved(st["method"]):
            m = st["method"]
            if m == "systemd":
                _unit_path().write_text(_unit_text())
                _systemctl("daemon-reload")
            elif m == "xdg-autostart":
                _desktop_path().write_text(_desktop_text())
            elif m == "windows-startup":
                _win_set(_win_cmdline())
    except Exception:  # noqa: BLE001 - best effort at startup
        pass
