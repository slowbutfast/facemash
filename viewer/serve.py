#!/usr/bin/env python3
"""Serve the live viewer.  Open http://localhost:8000 while run.py is running.

    python viewer/serve.py                 # serves viewer/ and ../out
    python viewer/serve.py --out /path/to/out --port 8000

(Opening index.html directly from disk does not work: browsers block file:// fetches.)

`GET /export-print?name=<name>` solidifies the named mesh (composite or a person from the
current manifest) into a watertight binary STL and returns it as a download.
"""
import argparse
import functools
import http.server
import json
import os
import socketserver
import sys
import tempfile
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if ROOT not in sys.path:                                  # facecast lives at the repo root
    sys.path.insert(0, ROOT)


class Handler(http.server.SimpleHTTPRequestHandler):
    out_dir = os.path.join(HERE, "..", "out")
    config_path = os.path.join(ROOT, "config.yaml")

    def translate_path(self, path):
        clean = path.split("?", 1)[0].split("#", 1)[0]
        if clean.startswith("/out/"):
            rel = clean[len("/out/"):]
            full = os.path.normpath(os.path.join(self.out_dir, rel))
            if not full.startswith(os.path.normpath(self.out_dir)):
                return os.path.join(self.out_dir, "__forbidden__")
            return full
        return super().translate_path(path)

    def _plain(self, code, msg):
        body = (msg.rstrip("\n") + "\n").encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _manifest_names(self):
        try:
            with open(os.path.join(self.out_dir, "manifest.json")) as f:
                man = json.load(f)
        except (OSError, ValueError):
            return set()
        names = {p.get("name") for p in man.get("people", []) if p.get("name")}
        if man.get("composite") and man["composite"].get("name"):
            names.add(man["composite"]["name"])
        return names

    def do_GET(self):
        if self.path.split("?")[0] != "/export-print":
            return super().do_GET()
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        name = q.get("name", ["composite"])[0] or "composite"
        # whitelist against the manifest BEFORE any path is built (closes path traversal)
        if name not in self._manifest_names():
            self._plain(404, f"unknown mesh name: {name!r}")
            return
        obj = os.path.join(self.out_dir, name + ".obj")
        if not os.path.exists(obj):
            self._plain(404, f"{name}.obj has not been exported yet")
            return
        try:
            from facecast.config import load_config
            from facecast.printable import PrintExportError, export_print
        except Exception as e:                             # numpy/facecast missing: keep serving
            self._plain(500, f"print export unavailable: {e}")
            return
        try:
            cfg = load_config(self.config_path)
            fd, tmp = tempfile.mkstemp(suffix=".stl")
            os.close(fd)
            try:
                export_print(obj, tmp, cfg.print_scale, cfg.print_base_mm)
                with open(tmp, "rb") as f:
                    data = f.read()
            finally:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
        except PrintExportError as e:
            self._plain(422, f"print export failed: {e}")
            return
        except Exception as e:                             # bad config, IO error, ...
            self._plain(500, f"print export failed: {e}")
            return
        self.send_response(200)
        self.send_header("Content-Type", "model/stl")
        self.send_header("Content-Disposition", f'attachment; filename="{name}_print.stl"')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        """POST /restart -> drop a flag file the scanner picks up within half a second."""
        if self.path.split("?")[0] != "/restart":
            self.send_error(404)
            return
        try:
            with open(os.path.join(self.out_dir, ".restart"), "w") as f:
                f.write("restart\n")
        except OSError as e:
            self.send_error(500, str(e))
            return
        self.send_response(204)
        self.end_headers()

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, *a):
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(HERE, "..", "out"))
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--config", default=os.path.join(ROOT, "config.yaml"))
    ap.add_argument("--open", action="store_true", help="open the viewer in the default browser")
    a = ap.parse_args()
    Handler.out_dir = os.path.abspath(a.out)
    Handler.config_path = os.path.abspath(a.config)
    os.makedirs(Handler.out_dir, exist_ok=True)
    handler = functools.partial(Handler, directory=HERE)
    socketserver.ThreadingTCPServer.allow_reuse_address = True
    srv = None
    for port in range(a.port, a.port + 20):                 # first free port
        try:
            srv = socketserver.ThreadingTCPServer(("127.0.0.1", port), handler)
            break
        except OSError:
            continue
    if srv is None:
        raise SystemExit(f"no free port in {a.port}-{a.port + 19}")
    url = f"http://localhost:{port}"
    print(f"[viewer] {url}   <- paste this into your web browser (not the terminal)")
    if a.open:
        import threading, webbrowser
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    with srv:
        srv.serve_forever()


if __name__ == "__main__":
    main()
