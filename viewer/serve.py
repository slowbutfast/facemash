#!/usr/bin/env python3
"""Serve the live viewer.  Open http://localhost:8000 while run.py is running.

    python viewer/serve.py                 # serves viewer/ and ../out
    python viewer/serve.py --out /path/to/out --port 8000

(Opening index.html directly from disk does not work: browsers block file:// fetches.)
"""
import argparse
import functools
import http.server
import os
import socketserver

HERE = os.path.dirname(os.path.abspath(__file__))


class Handler(http.server.SimpleHTTPRequestHandler):
    out_dir = os.path.join(HERE, "..", "out")

    def translate_path(self, path):
        clean = path.split("?", 1)[0].split("#", 1)[0]
        if clean.startswith("/out/"):
            rel = clean[len("/out/"):]
            full = os.path.normpath(os.path.join(self.out_dir, rel))
            if not full.startswith(os.path.normpath(self.out_dir)):
                return os.path.join(self.out_dir, "__forbidden__")
            return full
        return super().translate_path(path)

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
    ap.add_argument("--open", action="store_true", help="open the viewer in the default browser")
    a = ap.parse_args()
    Handler.out_dir = os.path.abspath(a.out)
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
