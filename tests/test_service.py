"""Background collection switch: systemd / autostart entries (with a fake systemctl so the
real system is never touched) and the --background process's wait-and-take-over behaviour."""
import os as _os, sys as _sys  # noqa: E401
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import _isolate  # noqa: F401  (must come first: keeps tests away from your real data/)
import json
import os
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp(prefix="wowgold-svc-"))

FAKE_SYSTEMCTL = """#!/bin/sh
# records calls; 'enable'/'disable' flip a state file
echo "$@" >> "{log}"
case "$2" in
  show-environment) [ -f "{tmp}/no-systemd" ] && exit 1; exit 0 ;;
  is-enabled) if [ -f "{state}" ]; then echo enabled; else echo disabled; exit 1; fi ;;
  enable) touch "{state}" ;;
  disable) rm -f "{state}" ;;
esac
exit 0
"""


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def ping(port):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=1) as r:
            return json.loads(r.read()).get("app") == "wowgold"
    except OSError:
        return False


def wait_for(cond, timeout=20):
    t = time.time()
    while time.time() - t < timeout:
        if cond():
            return True
        time.sleep(0.2)
    return False


class ServiceSwitch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.log, cls.state = TMP / "systemctl.log", TMP / "enabled"
        fake = TMP / "systemctl"
        fake.write_text(FAKE_SYSTEMCTL.format(log=cls.log, state=cls.state, tmp=TMP))
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        cls.env = {"WOWGOLD_SYSTEMCTL": str(fake), "XDG_CONFIG_HOME": str(TMP / "xdg")}
        cls.patch = mock.patch.dict(os.environ, cls.env)
        cls.patch.start()
        from wowgold import service
        cls.service = service

    @classmethod
    def tearDownClass(cls):
        cls.patch.stop()

    def setUp(self):
        self.service.method.cache_clear()
        (TMP / "no-systemd").unlink(missing_ok=True)
        self.state.unlink(missing_ok=True)
        self.log.write_text("")

    def test_systemd_enable_repair_disable(self):
        svc = self.service
        self.assertEqual(svc.method(), "systemd")
        st = svc.enable()
        self.assertTrue(st["enabled"] and st["path_ok"], st)
        unit = svc._unit_path().read_text()
        self.assertIn('run.py" "--background"', unit)
        self.assertIn(f"WorkingDirectory={ROOT}\n", unit)  # bare path: systemd takes quotes literally
        self.assertIn("enable --now", self.log.read_text())
        # the portable folder moved: the unit is repaired on next start
        svc._unit_path().write_text(unit.replace(str(ROOT), "/old/place"))
        self.assertFalse(svc.status()["path_ok"])
        svc.repair()
        self.assertTrue(svc.status()["path_ok"])
        st = svc.disable()
        self.assertFalse(st["enabled"])
        self.assertFalse(svc._unit_path().exists())
        calls = self.log.read_text()
        self.assertIn("--user disable", calls)
        self.assertNotIn("disable --now", calls)  # never kills the copy serving the page

    @unittest.skipUnless(shutil.which("systemd-analyze"), "needs systemd")
    def test_unit_file_passes_systemd_validation(self):
        """The fake systemctl can't catch bad unit syntax: ask systemd itself."""
        svc = self.service
        tmp = Path(tempfile.mkdtemp(prefix="unit check %d "))  # spaces and % in the path
        (tmp / "run.py").write_text("")
        with mock.patch.object(svc.config, "ROOT", tmp):
            unit = svc._unit_text()
        path = tmp / "wowgold-finder-check.service"
        path.write_text(unit)
        r = subprocess.run(["systemd-analyze", "--user", "verify", str(path)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr + unit)
        # and the validator does reject the old quoted WorkingDirectory
        path.write_text(unit.replace(f"WorkingDirectory={svc._path(tmp)}", f'WorkingDirectory="{tmp}"'))
        r = subprocess.run(["systemd-analyze", "--user", "verify", str(path)], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)

    def test_autostart_fallback_without_systemd(self):
        svc = self.service
        (TMP / "no-systemd").write_text("")
        self.assertEqual(svc.method(), "xdg-autostart")
        with mock.patch.object(svc, "_spawn_detached") as spawn:
            st = svc.enable()
        spawn.assert_called_once()  # starts collecting now, not only after the next log in
        self.assertTrue(st["enabled"], st)
        self.assertIn("--background", svc._desktop_path().read_text())
        self.assertFalse(svc.disable()["enabled"])
        self.assertFalse(svc._desktop_path().exists())


class BackgroundProcess(unittest.TestCase):
    """Real processes: --background serves the app silently, logs to a file, and waits for
    a copy that's already open before taking over."""

    def run_app(self, *args, extra=None):
        env = {**os.environ, "WOWGOLD_DATA_DIR": str(self.data), "WOWGOLD_REFRESH_MINUTES": "0",
               "WOWGOLD_PORT": str(self.port), "WOWGOLD_BG_WAIT": "1", **(extra or {})}
        p = subprocess.Popen([sys.executable, str(ROOT / "run.py"), *args], env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.procs.append(p)
        return p

    def setUp(self):
        self.port = free_port()
        self.data = Path(tempfile.mkdtemp(prefix="wowgold-bgdata-"))
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            p.kill()
            p.wait()

    def test_background_serves_and_logs(self):
        self.run_app("--background")
        self.assertTrue(wait_for(lambda: ping(self.port)))
        log = (self.data / "wowgold.log").read_text()
        self.assertIn("running in the background", log)

    def test_restart_and_quit_buttons(self):
        proc = self.run_app("--no-browser")
        self.assertTrue(wait_for(lambda: ping(self.port)))

        def post(action):
            req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/app", method="POST",
                                         data=json.dumps({"action": action}).encode(),
                                         headers={"X-WoWGold": "1", "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=5) as r:
                return json.loads(r.read())

        self.assertTrue(post("restart")["ok"])
        time.sleep(1.5)
        self.assertTrue(wait_for(lambda: ping(self.port)), "app should come back after restart")
        self.assertIsNone(proc.poll(), "restart keeps the same process (exec), so launchers/services keep tracking it")
        self.assertTrue(post("quit")["ok"])
        self.assertTrue(wait_for(lambda: proc.poll() is not None, timeout=10))
        self.assertFalse(ping(self.port))

    def test_waits_for_open_copy_then_takes_over(self):
        enabled = TMP / "bg-enabled"
        enabled.write_text("")
        fake = TMP / "systemctl-bg"
        fake.write_text(FAKE_SYSTEMCTL.format(log=TMP / "bg.log", state=enabled, tmp=TMP / "never"))
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        env = {"WOWGOLD_SYSTEMCTL": str(fake), "XDG_CONFIG_HOME": str(TMP / "xdg-bg")}
        front = self.run_app("--no-browser", extra=env)
        self.assertTrue(wait_for(lambda: ping(self.port)))
        back = self.run_app("--background", extra=env)
        time.sleep(2.5)
        self.assertIsNone(back.poll(), "background copy should wait, not exit")
        self.assertIn("waiting for it to close", (self.data / "wowgold.log").read_text())
        front.kill()
        front.wait()
        self.assertTrue(wait_for(lambda: ping(self.port) and back.poll() is None, timeout=30))
        # switched off while waiting -> the waiting copy exits by itself
        enabled.unlink()
        back.kill()
        back.wait()
        front2 = self.run_app("--no-browser", extra=env)
        self.assertTrue(wait_for(lambda: ping(self.port)))
        back2 = self.run_app("--background", extra=env)
        self.assertTrue(wait_for(lambda: back2.poll() is not None, timeout=20))


@unittest.skipUnless(sys.platform.startswith("linux"), "systemd")
class TestCopiesNeverTouchYourStartupEntry(unittest.TestCase):
    """A test or scratch copy of the app (WOWGOLD_TESTING) runs with its own data folder and
    port. Its start-up 'repair' once rewrote the real systemd unit with those settings, so the
    next login would have started the app on a test folder. Here systemctl is found on PATH
    (as on a real system), the service has its real name and the unit says something else."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="wowgold-handsoff-"))
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        fake = bin_dir / "systemctl"
        fake.write_text(FAKE_SYSTEMCTL.format(log=self.tmp / "calls.log", state=self.tmp / "enabled", tmp=self.tmp))
        fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
        (self.tmp / "enabled").write_text("")
        self.unit = self.tmp / "xdg" / "systemd" / "user" / "wowgold-finder.service"
        self.unit.parent.mkdir(parents=True)
        self.original = "[Service]\nExecStart=/your/real/app/run.py --background\n"
        self.unit.write_text(self.original)
        self.env = {k: v for k, v in os.environ.items() if k not in ("WOWGOLD_SERVICE_NAME", "WOWGOLD_SYSTEMCTL")}
        self.env.update({"PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
                         "XDG_CONFIG_HOME": str(self.tmp / "xdg"), "WOWGOLD_TESTING": "1"})

    def test_repair_enable_disable_refuse(self):
        import importlib
        from wowgold import service
        try:
            with mock.patch.dict(os.environ, self.env, clear=True):
                svc = importlib.reload(service)
                self.assertEqual(svc.SERVICE, "wowgold-finder")
                self.assertEqual(svc.method(), "systemd")
                self.assertTrue(svc.hands_off())
                svc.repair()
                self.assertEqual(self.unit.read_text(), self.original)
                self.assertRaises(RuntimeError, svc.enable)
                self.assertRaises(RuntimeError, svc.disable)
                self.assertEqual(self.unit.read_text(), self.original)
                # the real app (no WOWGOLD_TESTING) still repairs a moved folder
                del os.environ["WOWGOLD_TESTING"]
                self.assertFalse(svc.hands_off())
        finally:
            importlib.reload(service)

    def test_another_copy_never_takes_the_entry_over(self):
        """5 Dec: a demo started from a worktree (own data folder, fake Blizzard servers, no
        WOWGOLD_TESTING) "repaired" the real unit to start that worktree, which was deleted
        later, so the service didn't come back. Only a folder that's gone counts as moved."""
        import importlib
        from wowgold import service
        installed = self.tmp / "installed app"
        installed.mkdir()
        (installed / "run.py").write_text("")
        theirs = (f"[Service]\nWorkingDirectory={installed}\n"
                  f'ExecStart="/usr/bin/python3" "{installed}/run.py" "--background"\n')
        self.unit.write_text(theirs)
        env = {k: v for k, v in self.env.items() if k != "WOWGOLD_TESTING"}
        env.update(WOWGOLD_DATA_DIR=str(self.tmp / "demo-data"), WOWGOLD_API_BASE="http://127.0.0.1:39799")
        try:
            with mock.patch.dict(os.environ, env, clear=True):
                svc = importlib.reload(service)
                self.assertFalse(svc.hands_off())
                self.assertFalse(svc.status()["path_ok"])  # it does differ from this copy
                svc.repair()
                self.assertEqual(self.unit.read_text(), theirs)
                # same folder as the entry, other settings (a scratch data folder): still theirs
                ours = theirs.replace(str(installed), str(svc.config.ROOT))
                self.unit.write_text(ours)
                svc.repair()
                self.assertEqual(self.unit.read_text(), ours)
                # the installed folder really moved (or was deleted): now it's repointed here
                self.unit.write_text(theirs)
                shutil.rmtree(installed)
                svc.repair()
                self.assertIn(f"WorkingDirectory={svc.config.ROOT}\n", self.unit.read_text())
                self.assertIn("daemon-reload", (self.tmp / "calls.log").read_text())
        finally:
            importlib.reload(service)

    def test_entry_folder_read_back_for_every_method(self):
        from wowgold import service as svc
        with mock.patch.object(svc, "_win_get", return_value='"C:\\Games\\WoW Gold\\python\\pythonw.exe" '
                                                            '"C:\\Games\\WoW Gold\\run.py" --background'):
            self.assertEqual(str(svc._entry_root("windows-startup")).replace("\\", "/"), "C:/Games/WoW Gold")
        with mock.patch.object(svc, "_win_get", return_value=None):
            self.assertIsNone(svc._entry_root("windows-startup"))
        desk = self.tmp / "e.desktop"
        desk.write_text("[Desktop Entry]\nExec=x\nPath=/opt/wow gold\n")
        with mock.patch.object(svc, "_desktop_path", return_value=desk):
            self.assertEqual(svc._entry_root("xdg-autostart"), Path("/opt/wow gold"))
        unit = self.tmp / "u.service"
        unit.write_text("[Service]\nWorkingDirectory=/a/100%%/app\n")
        with mock.patch.object(svc, "_unit_path", return_value=unit):
            self.assertEqual(svc._entry_root("systemd"), Path("/a/100%/app"))
            self.assertTrue(svc._entry_moved("systemd"))  # nothing at /a/100%/app
        with mock.patch.object(svc, "_unit_path", return_value=self.tmp / "missing.service"):
            self.assertIsNone(svc._entry_root("systemd"))
            self.assertFalse(svc._entry_moved("systemd"))  # can't tell: leave it

    def test_demo_is_a_hands_off_copy(self):
        """tools/demo.py: the background switch refuses, the WoW folder isn't found, the real
        data folder is refused."""
        import importlib
        sys.path.insert(0, str(ROOT / "tools"))
        import demo
        from wowgold import addon, config, service
        env = {k: v for k, v in self.env.items() if k != "WOWGOLD_SYSTEMCTL"}
        env.update(demo.demo_env(str(self.tmp / "demo")))
        try:
            with mock.patch.dict(os.environ, env, clear=True):
                svc = importlib.reload(service)
                self.assertTrue(svc.hands_off())
                svc.repair()
                self.assertRaises(RuntimeError, svc.enable)
                self.assertEqual(self.unit.read_text(), self.original)
                self.assertEqual(addon.candidates(), [])
                self.assertRaises(RuntimeError, config.guard, ROOT / "data" / "config.json")
        finally:
            importlib.reload(service)

    def test_a_test_copy_started_in_the_background_leaves_it_alone(self):
        port = free_port()
        env = dict(self.env, WOWGOLD_DATA_DIR=str(self.tmp / "data"), WOWGOLD_PORT=str(port),
                   WOWGOLD_REFRESH_MINUTES="0")
        p = subprocess.Popen([sys.executable, str(ROOT / "run.py"), "--background"], env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            self.assertTrue(wait_for(lambda: ping(port)), "app should start")
            self.assertEqual(self.unit.read_text(), self.original)
            calls = self.tmp / "calls.log"
            self.assertNotIn("daemon-reload", calls.read_text() if calls.exists() else "")
        finally:
            p.kill()
            p.wait()


class TestsAreIsolated(unittest.TestCase):
    def test_tests_never_reach_the_real_startup_entry(self):
        self.assertEqual(os.environ["WOWGOLD_SERVICE_NAME"], "wowgold-finder-test")
        self.assertFalse(Path(os.environ["WOWGOLD_SYSTEMCTL"]).exists())
        self.assertNotEqual(Path(os.environ["XDG_CONFIG_HOME"]), Path.home() / ".config")


if __name__ == "__main__":
    unittest.main()
