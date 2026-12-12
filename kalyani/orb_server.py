"""Local HUD/integration server for kalyani. Binds 127.0.0.1 only.

HTTP endpoints:
  GET  /                     -> web/index.html (the built-in web HUD)
  GET  /app.js, /vendor/...  -> static files from web/
  GET  /events               -> SSE stream of {"type": state|transcript|result|energy, "data": ...}
  GET  /backend              -> current llm backend name
  POST /ptt/start | /ptt/stop
  POST /backend   body=name

WebSocket endpoint (for custom UIs, e.g. the react-ai-orb demo):
  GET  /ws  (Upgrade: websocket)
    server -> client, JSON text frames: {"type": "state"|"transcript"|"result"|"energy"|"backend", "data": ...}
    client -> server: {"type": "ptt_down"}, {"type": "ptt_up"}, {"type": "backend", "data": "groq"}
"""
from __future__ import annotations

import base64
import hashlib
import json
import queue
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".jsx": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
}


class _WSClient:
    def __init__(self, wfile):
        self.wfile = wfile
        self.lock = threading.Lock()
        self.alive = True

    def send(self, obj: dict) -> None:
        payload = json.dumps(obj).encode()
        header = bytearray([0x81])  # FIN + text frame
        n = len(payload)
        if n < 126:
            header.append(n)
        elif n < 65536:
            header.append(126)
            header += n.to_bytes(2, "big")
        else:
            header.append(127)
            header += n.to_bytes(8, "big")
        try:
            with self.lock:
                self.wfile.write(bytes(header) + payload)
                self.wfile.flush()
        except Exception:
            self.alive = False

    def pong(self, payload: bytes) -> None:
        try:
            with self.lock:
                self.wfile.write(bytes([0x8A, len(payload)]) + payload)
                self.wfile.flush()
        except Exception:
            self.alive = False


def _read_ws_frame(rfile) -> tuple[int | None, bytes]:
    hdr = rfile.read(2)
    if len(hdr) < 2:
        return None, b""
    opcode = hdr[0] & 0x0F
    length = hdr[1] & 0x7F
    if length == 126:
        length = int.from_bytes(rfile.read(2) or b"\0\0", "big")
    elif length == 127:
        length = int.from_bytes(rfile.read(8) or b"\0" * 8, "big")
    mask = rfile.read(4) if hdr[1] & 0x80 else b""
    payload = b""
    while len(payload) < length:
        chunk = rfile.read(length - len(payload))
        if not chunk:
            break
        payload += chunk
    if mask:
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return opcode, payload


class OrbServer:
    def __init__(self, host: str, port: int, on_ptt_start, on_ptt_stop,
                 on_backend, on_get_backend):
        self._sse_clients: list[queue.Queue] = []
        self._ws_clients: list[_WSClient] = []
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

                if path == "/ws" and self.headers.get("Upgrade", "").lower() == "websocket":
                    key = self.headers["Sec-WebSocket-Key"]
                    accept = base64.b64encode(
                        hashlib.sha1((key + WS_GUID).encode()).digest()).decode()
                    self.send_response(101)
                    self.send_header("Upgrade", "websocket")
                    self.send_header("Connection", "Upgrade")
                    self.send_header("Sec-WebSocket-Accept", accept)
                    self.end_headers()
                    client = _WSClient(self.wfile)
                    with outer._lock:
                        outer._ws_clients.append(client)
                    client.send({"type": "backend", "data": on_get_backend()})
                    try:
                        while client.alive:
                            opcode, payload = _read_ws_frame(self.rfile)
                            if opcode is None or opcode == 8:  # EOF / close
                                break
                            if opcode == 9:  # ping -> pong
                                client.pong(payload)
                                continue
                            if opcode == 1:
                                try:
                                    msg = json.loads(payload.decode())
                                except Exception:
                                    continue
                                t = msg.get("type")
                                if t == "ptt_down":
                                    on_ptt_start()
                                elif t == "ptt_up":
                                    on_ptt_stop()
                                elif t == "backend":
                                    on_backend(str(msg.get("data", "")))
                    finally:
                        client.alive = False
                        with outer._lock:
                            if client in outer._ws_clients:
                                outer._ws_clients.remove(client)
                    return

                if path == "/events":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    q: queue.Queue = queue.Queue()
                    with outer._lock:
                        outer._sse_clients.append(q)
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
                            if q in outer._sse_clients:
                                outer._sse_clients.remove(q)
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
        """Send an event to every SSE and WebSocket client."""
        with self._lock:
            for q in self._sse_clients:
                q.put(event)
            for c in self._ws_clients:
                if c.alive:
                    c.send(event)

    def start(self) -> None:
        self._thread.start()

    def url(self) -> str:
        host, port = self.httpd.server_address[:2]
        return f"http://{host}:{port}/"
