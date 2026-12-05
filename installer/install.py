"""WoW Gold Finder installer for Windows and Linux.

Started by Install.bat (Windows) or the self-extracting .run file (Linux) with the Python that
ships in the package. It:
  - copies the app to your user folder (no admin rights needed); an existing install keeps its
    data (API key, settings, price history),
  - adds shortcuts (Start menu + desktop on Windows, the app menu on Linux) and an uninstaller,
  - finds WoW: Forever and installs the in-game addon into its Interface/AddOns folder, or asks
    you for the folder (type it, or pick it in a folder dialog) if it can't find it.

Usage: install.py [--prefix DIR] [--wow-dir DIR] [--no-addon] [--yes] [--no-start]
       install.py --uninstall [--purge] [--yes]
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

PKG = Path(__file__).resolve().parent.parent  # the unpacked package: wowgold/, web/, addon/, python/
sys.path.insert(0, str(PKG))

APP = "WoW Gold Finder"
WIN = sys.platform == "win32"
KEEP = ("data", "wow_dir.txt")               # never touched by an update
ITEMS = ("run.py", "README.md", "START HERE.txt", "WoWGold.bat" if WIN else "WoWGold.sh",
         "wowgold", "web", "addon", "installer", "snapshot", "python")
DROPPED = ("private",)                       # shipped by older versions, removed on update
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\WoWGoldFinder"
PORT = 8650


def version():
    try:
        from wowgold.server import VERSION
        return VERSION
    except Exception:  # noqa: BLE001
        return "?"


def default_prefix():
    if WIN:
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Programs" / APP
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "wowgold-finder"


# ---- asking questions: a terminal if there is one, otherwise a dialog --------------------

class Ask:
    def __init__(self, yes):
        self.yes = yes
        self.tty = sys.stdin is not None and sys.stdin.isatty()
        self.gui = None
        if not self.tty and not WIN:
            self.gui = shutil.which("kdialog") and "kdialog" or shutil.which("zenity") and "zenity"

    def say(self, text):
        print(text)
        if self.gui and not self.yes:
            self._dialog(["--msgbox", text], ["--info", "--text", text])

    def yes_no(self, question, default=True):
        if self.yes:
            return default
        if self.tty:
            ans = input(f"{question} [{'Y/n' if default else 'y/N'}] ").strip().lower()
            return default if not ans else ans.startswith("y")
        if self.gui:
            return self._dialog(["--yesno", question], ["--question", "--text", question]) == 0
        if WIN:
            return _win_yes_no(question, default)
        return default

    def folder(self, prompt, start=""):
        """A folder path from the user, or "" to skip."""
        if self.yes:
            return ""
        if self.tty:
            print(prompt)
            print("  (type or paste the folder, Enter on its own to skip"
                  + (", or type 'browse' to pick it in a window)" if (WIN or self._gui_available()) else ")"))
            ans = input("> ").strip().strip('"').strip("'")
            if ans.lower() == "browse":
                return self._pick(start)
            return ans
        return self._pick(start)

    def _gui_available(self):
        return bool(shutil.which("kdialog") or shutil.which("zenity"))

    def _pick(self, start):
        if WIN:
            return _win_folder_dialog(start)
        tool = shutil.which("kdialog") and "kdialog" or shutil.which("zenity") and "zenity"
        if tool == "kdialog":
            r = subprocess.run(["kdialog", "--getexistingdirectory", start or str(Path.home())], capture_output=True, text=True)
        elif tool == "zenity":
            r = subprocess.run(["zenity", "--file-selection", "--directory", "--filename", (start or str(Path.home())) + "/"],
                               capture_output=True, text=True)
        else:
            return ""
        return r.stdout.strip() if r.returncode == 0 else ""

    def _dialog(self, kd, zen):
        cmd = (["kdialog", "--title", APP] + kd) if self.gui == "kdialog" else (["zenity", "--title", APP] + zen)
        return subprocess.run(cmd).returncode


def _powershell(script):
    exe = shutil.which("powershell") or shutil.which("pwsh")
    if not exe:
        return None
    r = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
                       capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def _win_folder_dialog(start):
    start = start.replace("'", "''")
    out = _powershell(
        "Add-Type -AssemblyName System.Windows.Forms; $d = New-Object System.Windows.Forms.FolderBrowserDialog; "
        "$d.Description = 'Pick the _forever_ folder inside your World of Warcraft folder'; "
        f"$d.SelectedPath = '{start}'; if ($d.ShowDialog() -eq 'OK') {{ $d.SelectedPath }}")
    return out or ""


def _win_yes_no(question, default):
    q = question.replace("'", "''")
    out = _powershell("Add-Type -AssemblyName PresentationFramework; "
                      f"[System.Windows.MessageBox]::Show('{q}', '{APP}', 'YesNo')")
    return default if out is None else out == "Yes"


# ---- the app ----------------------------------------------------------------------------

def _locked(lockfile):
    """True if a running copy of the app holds this install's instance lock."""
    if not lockfile.exists():
        return False
    try:
        fh = open(lockfile, "a+")
    except OSError:
        return False
    try:
        if WIN:
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        return False
    except OSError:
        return True
    finally:
        fh.close()


def running_from(prefix):
    """If a copy of the app is running from `prefix` (it holds that folder's instance lock),
    ask it to quit: its files are about to be replaced. A copy running from anywhere else is
    left alone. -> True if one was running."""
    lock = prefix / "data" / "wowgold.lock"
    if not _locked(lock):
        return False
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{PORT}/api/app", data=b'{"action": "quit"}', method="POST",
                                     headers={"X-WoWGold": "1", "Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=5).read()
    except Exception:  # noqa: BLE001 - it may be on another port; wait for it anyway
        pass
    for _ in range(40):
        if not _locked(lock):
            break
        time.sleep(0.5)
    return True


def copy_app(prefix):
    prefix.mkdir(parents=True, exist_ok=True)
    if prefix.resolve() == PKG.resolve():
        return
    for name in DROPPED:
        old = prefix / name
        if old.is_dir() and not old.is_symlink():
            shutil.rmtree(old, ignore_errors=True)
    for name in ITEMS:
        src, dest = PKG / name, prefix / name
        if not src.exists():
            continue
        if dest.is_dir() and not dest.is_symlink():
            shutil.rmtree(dest, ignore_errors=True)
        elif dest.exists() or dest.is_symlink():
            dest.unlink()
        if src.is_dir():
            shutil.copytree(src, dest, symlinks=True)
        else:
            shutil.copy2(src, dest)
    if not WIN:
        for f in ("WoWGold.sh", "run.py", "python/bin/python3"):
            if (prefix / f).exists():
                os.chmod(prefix / f, 0o755)
    (prefix / "data").mkdir(exist_ok=True)


def launcher(prefix):
    return prefix / ("WoWGold.bat" if WIN else "WoWGold.sh")


def python_exe(prefix):
    return prefix / "python" / ("python.exe" if WIN else "bin/python3")


def fetch_prices(prefix):
    """A new install: the past 7 days of shared prices now, so the app has them on its first start
    (it fetches them itself when this can't, e.g. without internet). -> True when it got them."""
    py = python_exe(prefix)
    py = py if py.exists() else Path(sys.executable)
    print("Downloading the past 7 days of prices...", flush=True)
    try:
        r = subprocess.run([str(py), "-m", "wowgold.feed"], cwd=str(prefix), capture_output=True, text=True,
                           timeout=15 * 60, **({"creationflags": 0x08000000} if WIN else {}))
    except (OSError, subprocess.SubprocessError) as e:
        print(f"Couldn't download them now ({e}): the app gets them when it starts.")
        return False
    out = (r.stdout or "").strip().splitlines()
    if out:
        print(out[-1])
    return r.returncode == 0


def make_shortcuts(prefix, desktop=True):
    made = []
    if WIN:
        targets = [Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs" / f"{APP}.lnk"]
        if desktop:
            targets.append(Path.home() / "Desktop" / f"{APP}.lnk")
        def q(v):  # a PowerShell single-quoted string
            return "'" + str(v).replace("'", "''") + "'"
        for lnk in targets:
            ok = _powershell(
                f"$s = (New-Object -ComObject WScript.Shell).CreateShortcut({q(lnk)}); "
                f"$s.TargetPath = {q(launcher(prefix))}; $s.WorkingDirectory = {q(prefix)}; "
                "$s.WindowStyle = 7; $s.Description = 'WoW Gold Finder'; $s.Save(); 'ok'")
            if ok == "ok":
                made.append(str(lnk))
        return made
    apps = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "applications"
    apps.mkdir(parents=True, exist_ok=True)
    entry = (f"[Desktop Entry]\nType=Application\nName={APP}\nComment=Gold-making finder for WoW: Forever\n"
             f"Exec=\"{launcher(prefix)}\"\nPath={prefix}\nIcon=applications-games\nTerminal=false\n"
             "Categories=Game;Utility;\n")
    (apps / "wowgold-finder.desktop").write_text(entry)
    made.append(str(apps / "wowgold-finder.desktop"))
    bindir = Path.home() / ".local/bin"
    bindir.mkdir(parents=True, exist_ok=True)
    cmd = bindir / "wowgold-finder"
    if cmd.is_symlink() or cmd.exists():
        cmd.unlink()
    cmd.write_text(f"#!/bin/sh\nexec \"{launcher(prefix)}\" \"$@\"\n")
    os.chmod(cmd, 0o755)
    made.append(str(cmd))
    un = bindir / "wowgold-finder-uninstall"
    un.write_text(f"#!/bin/sh\nexec \"{python_exe(prefix)}\" \"{prefix / 'installer' / 'install.py'}\" --uninstall \"$@\"\n")
    os.chmod(un, 0o755)
    made.append(str(un))
    return made


def register_uninstaller(prefix):
    if not WIN:
        return
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as k:
        cmd = f'"{python_exe(prefix)}" "{prefix / "installer" / "install.py"}" --uninstall'
        for name, value in (("DisplayName", APP), ("DisplayVersion", version()), ("Publisher", APP),
                            ("InstallLocation", str(prefix)), ("UninstallString", cmd),
                            ("DisplayIcon", str(python_exe(prefix)))):
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
        winreg.SetValueEx(k, "NoModify", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(k, "NoRepair", 0, winreg.REG_DWORD, 1)


# ---- the addon --------------------------------------------------------------------------

def normalise_wow(path):
    """The _forever_ folder for a path the user gave (the World of Warcraft folder works too)."""
    if not path:
        return None
    p = Path(os.path.expandvars(os.path.expanduser(path.strip().strip('"').strip("'"))))
    for cand in (p, p / "_forever_", p / "World of Warcraft" / "_forever_"):
        if cand.name == "_forever_" and cand.is_dir():
            return cand
    from wowgold import addon
    return p if addon.looks_like_wow(p) else None


def choose_wow(ask, given):
    from wowgold import addon
    if given:
        wow = normalise_wow(given)
        if not wow:
            ask.say(f"{given} doesn't look like a WoW: Forever folder (expected the _forever_ folder).")
        return wow
    found = next((c for c in addon.candidates() if addon.looks_like_wow(c)), None)
    while True:
        if found:
            if ask.yes_no(f"Found WoW: Forever at\n  {found}\nInstall the in-game addon there?"):
                return found
            path = ask.folder("Where is WoW: Forever? Pick the _forever_ folder inside your World of Warcraft folder.",
                              str(found.parent))
        else:
            if ask.yes:
                print("WoW: Forever wasn't found, so the addon wasn't installed (use --wow-dir, or install it "
                      "later from the app's Setup page).")
                return None
            path = ask.folder("WoW: Forever wasn't found automatically. Where is it? Pick the _forever_ folder "
                              "inside your World of Warcraft folder.")
        if not path:
            print("Skipping the addon. You can install it later from the app: Setup -> In-game addon.")
            return None
        wow = normalise_wow(path)
        if wow:
            return wow
        ask.say(f"{path} doesn't look like a WoW: Forever folder. Look for the _forever_ folder inside "
                "World of Warcraft.")
        found = None


def install_addon(prefix, wow):
    from wowgold import addon
    first = addon.install_files(wow, PKG / "addon" / "WoWGoldFinder")
    (prefix / "wow_dir.txt").write_text(str(wow), encoding="utf-8")
    return first


# ---- install / uninstall ----------------------------------------------------------------

def install(args):
    ask = Ask(args.yes)
    prefix = Path(args.prefix).expanduser() if args.prefix else default_prefix()
    print(f"{APP} {version()} installer")
    print(f"Installing to {prefix}")
    upgrading = (prefix / "run.py").exists()
    was_running = running_from(prefix)
    copy_app(prefix)
    if not args.no_prices and not (prefix / "data" / "wowgold.db").exists():
        fetch_prices(prefix)
    shortcuts = make_shortcuts(prefix, desktop=not args.no_desktop)
    register_uninstaller(prefix)
    lines = [f"{APP} {version()} is installed in {prefix}" + (" (updated; your settings and price history are kept)" if upgrading else "")]
    if shortcuts:
        lines.append("Start it from " + ("the Start menu or the desktop shortcut." if WIN else
                                         "your app menu, or run: wowgold-finder"))
    if not args.no_addon:
        wow = choose_wow(ask, args.wow_dir)
        if wow:
            first = install_addon(prefix, wow)
            lines.append(f"The in-game addon is installed in {wow / 'Interface' / 'AddOns' / 'WoWGoldFinder'}.")
            if first:
                lines.append("Restart WoW once so it loads the new addon (a /reload isn't enough the first time).")
    lines.append("Uninstall: " + ("Windows Settings -> Apps -> WoW Gold Finder." if WIN else "run wowgold-finder-uninstall"))
    ask.say("\n".join(lines))
    if was_running:
        start(prefix, background=True)  # it was running before the update: bring it back
    elif not args.no_start and ask.yes_no(f"Start {APP} now?"):
        start(prefix)
    return 0


def start(prefix, background=False):
    if background and not WIN and shutil.which("systemctl"):
        unit = Path.home() / ".config/systemd/user/wowgold-finder.service"
        if unit.exists() and str(prefix) in unit.read_text():
            subprocess.run(["systemctl", "--user", "start", "wowgold-finder.service"])
            return
    cmd = [str(launcher(prefix))] + (["--background"] if background else [])
    if WIN:
        subprocess.Popen(["cmd", "/c", "start", "", "/min"] + cmd, cwd=str(prefix), creationflags=0x00000008)
    else:
        subprocess.Popen(cmd, cwd=str(prefix), start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def uninstall(args):
    ask = Ask(args.yes)
    prefix = PKG if (PKG / "run.py").exists() and not args.prefix else Path(args.prefix or default_prefix())
    if not ask.yes_no(f"Uninstall {APP} from {prefix}?"):
        return 1
    running_from(prefix)
    try:  # background collection: remove the login entry / service, but only if it's this copy's
        from wowgold import service
        st = service.status()
        if st.get("enabled") and st.get("path_ok"):
            service.disable()
    except Exception:  # noqa: BLE001
        pass
    wow_file = prefix / "wow_dir.txt"
    if wow_file.exists():
        addon_dir = Path(wow_file.read_text(encoding="utf-8").strip()) / "Interface" / "AddOns" / "WoWGoldFinder"
        if addon_dir.is_dir() and ask.yes_no(f"Also remove the in-game addon from\n  {addon_dir}?"):
            shutil.rmtree(addon_dir, ignore_errors=True)
    if WIN:
        for lnk in (Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs" / f"{APP}.lnk",
                    Path.home() / "Desktop" / f"{APP}.lnk"):
            if lnk.exists():
                lnk.unlink()
        try:
            import winreg
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY)
        except OSError:
            pass
    else:
        for f in (Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "applications/wowgold-finder.desktop",
                  Path.home() / ".local/bin/wowgold-finder", Path.home() / ".local/bin/wowgold-finder-uninstall"):
            if f.exists() or f.is_symlink():
                f.unlink()
    keep = () if args.purge else KEEP
    for child in list(prefix.iterdir()):
        if child.name in keep or (WIN and child.name == "python"):
            continue
        shutil.rmtree(child, ignore_errors=True) if child.is_dir() and not child.is_symlink() else child.unlink()
    if WIN:  # this uninstaller runs on python\python.exe: remove it once we've exited
        subprocess.Popen(f'cmd /c ping 127.0.0.1 -n 3 >nul & rmdir /s /q "{prefix / "python"}"'
                         + ("" if not args.purge else f' & rmdir /s /q "{prefix}"'),
                         shell=True, creationflags=0x00000008)
    elif args.purge:
        shutil.rmtree(prefix, ignore_errors=True)
    msg = f"{APP} was uninstalled."
    if not args.purge and (prefix / "data").exists():
        msg += f"\nYour settings and price history are still in {prefix / 'data'} (delete that folder to remove them)."
    ask.say(msg)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=f"Install {APP}")
    ap.add_argument("--prefix", help="install folder (default: your user's programs folder)")
    ap.add_argument("--wow-dir", help="the WoW: Forever folder (_forever_) for the in-game addon")
    ap.add_argument("--no-addon", action="store_true", help="don't install the in-game addon")
    ap.add_argument("--no-desktop", action="store_true", help="no desktop shortcut (Windows)")
    ap.add_argument("--no-start", action="store_true", help="don't offer to start the app")
    ap.add_argument("--no-prices", action="store_true", help="don't download the past 7 days of prices now")
    ap.add_argument("--yes", action="store_true", help="don't ask anything: use the defaults")
    ap.add_argument("--uninstall", action="store_true")
    ap.add_argument("--purge", action="store_true", help="with --uninstall: also delete your settings and history")
    args = ap.parse_args(argv)
    try:
        return uninstall(args) if args.uninstall else install(args)
    except KeyboardInterrupt:
        print("\nCancelled.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
