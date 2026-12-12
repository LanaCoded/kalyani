"""Local web HUD server for kalyani: serves the orb page, streams state over
SSE, and receives PTT/backend commands over POST. Binds 127.0.0.1 only.

Endpoints:
  GET  /                     -> web/index.html
  GET  /app.js, /vendor/...  -> static files from web/
  GET  /events               -> SSE stream of {"type": state|transcript|result, "data": ...}
  GET  /backend              -> current llm backend name
  POST /ptt/start | /ptt/stop
  POST /backend   body=name
"""
from __future__ import annotations

import json
import queue
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

WEB_DIR = Path(__file__).resolve().parent.parent / "web"

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
}


class OrbServer:
    def __init__(self, host: str, port: int, on_ptt_start, on_ptt_stop,
                 on_backend, on_get_backend):
        self._clients: list[queue.Queue] = []
        self._lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # quiet
                pass

            def _send(self, code: int, body: bytes = b"", ctype: str = "text/plain") -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                path = self.path.split("?")[0]
                if path == "/events":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    q: queue.Queue = queue.Queue()
                    with outer._lock:
                        outer._clients.append(q)
                    try:
                        self.wfile.write(b": connected\n\n")
                        self.wfile.flush()
                        while True:
                            event = q.get()
                            self.wfile.write(f"data: {json.dumps(event)}\n\n".encode())
                            self.wfile.flush()
                    except Exception:
                        pass
                    finally:
                        with outer._lock:
                            if q in outer._clients:
                                outer._clients.remove(q)
                    return
                if path == "/backend":
                    self._send(200, on_get_backend().encode())
                    return
                if path == "/":
                    path = "/index.html"
                f = (WEB_DIR / path.lstrip("/")).resolve()
                if not str(f).startswith(str(WEB_DIR.resolve())) or not f.is_file():
                    self._send(404, b"not found")
                    return
                self._send(200, f.read_bytes(),
                           _CONTENT_TYPES.get(f.suffix, "application/octet-stream"))

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length).decode() if length else ""
                if self.path == "/ptt/start":
                    on_ptt_start()
                elif self.path == "/ptt/stop":
                    on_ptt_stop()
                elif self.path == "/backend":
                    on_backend(body.strip())
                self._send(200, b"ok")

        self.httpd = ThreadingHTTPServer((host, port), Handler)
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def broadcast(self, event: dict) -> None:
        with self._lock:
            for q in self._clients:
                q.put(event)

    def start(self) -> None:
        self._thread.start()

    def url(self) -> str:
        host, port = self.httpd.server_address[:2]
        return f"http://{host}:{port}/"
