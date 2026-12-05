"""A fake GitHub for the shared prices: serves a folder (what tools/collect_feed.py --out wrote) as the
prerelease tagged `feed`, plus an ordinary "latest" release for the updater.

  GET /repos/<owner>/<repo>/releases/tags/feed   the listing (ETag; If-None-Match -> 304)
  GET /repos/<owner>/<repo>/releases/latest      the newest non-prerelease, as GitHub does
  GET /download/<name>                           302 to /objects/<name>, like browser_download_url
"""
import hashlib
import json
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class Handler(BaseHTTPRequestHandler):
    folder: Path = None
    log = []            # (kind, path): "api", "download"
    lock = threading.Lock()
    offline = False     # True: every request fails (a PC without internet)
    digests = True      # list sha256 digests like GitHub does

    def log_message(self, *a):
        pass

    def _send(self, code, body=b"", ctype="application/json", headers=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _assets(self):
        base = f"http://127.0.0.1:{self.server.server_address[1]}"
        out = []
        for p in sorted(self.folder.iterdir()) if self.folder.is_dir() else ():
            if not p.is_file() or p.name.endswith(".part"):
                continue
            data = p.read_bytes()
            a = {"name": p.name, "size": len(data),
                 "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(p.stat().st_mtime_ns // 10 ** 9)),
                 "browser_download_url": f"{base}/download/{urllib.parse.quote(p.name)}"}
            if self.digests:
                a["digest"] = "sha256:" + hashlib.sha256(data).hexdigest()
            out.append(a)
        return out

    def do_GET(self):
        if Handler.offline:
            self.close_connection = True
            return self._send(503, b'{"message": "offline"}')
        path = urllib.parse.urlparse(self.path).path
        if path.endswith("/releases/tags/feed"):
            with Handler.lock:
                Handler.log.append(("api", path))
            if not self.folder.is_dir():
                return self._send(404, b'{"message": "Not Found"}')
            body = json.dumps({"tag_name": "feed", "prerelease": True, "assets": self._assets()}).encode()
            etag = '"' + hashlib.sha256(body).hexdigest()[:20] + '"'
            if self.headers.get("If-None-Match") == etag:
                return self._send(304, headers={"ETag": etag})
            return self._send(200, body, headers={"ETag": etag})
        if path.endswith("/releases/latest"):
            with Handler.lock:
                Handler.log.append(("latest", path))
            return self._send(200, json.dumps({"tag_name": "v1.11.0", "prerelease": False, "body": "",
                                               "html_url": "x", "assets": []}).encode())
        if path.startswith("/download/"):
            return self._send(302, headers={"Location": "/objects/" + path[len("/download/"):]})
        if path.startswith("/objects/"):
            name = urllib.parse.unquote(path[len("/objects/"):])
            p = self.folder / name
            if "/" in name or not p.is_file():
                return self._send(404, b"{}")
            with Handler.lock:
                Handler.log.append(("download", name))
            return self._send(200, p.read_bytes(), "application/octet-stream")
        return self._send(404, b"{}")


def start(folder):
    Handler.folder = Path(folder)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}/repos/Floproast500/wowgold-finder/releases/tags/feed"


def downloads():
    with Handler.lock:
        return [n for k, n in Handler.log if k == "download"]


def api_calls():
    with Handler.lock:
        return [n for k, n in Handler.log if k == "api"]


def reset_log():
    with Handler.lock:
        Handler.log.clear()
