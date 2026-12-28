"""A small local web page. Standard library only. It listens on this computer only."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .desk import DeskError, QuoteDesk
from .reader import ReaderError

PAGE = Path(__file__).with_name("page.html")
MAX_MESSAGE = 20_000  # bytes
MAX_READ = 1_000_000  # read this much of a refused message, so the browser gets the answer
HOSTS = ("127.0.0.1", "localhost")
TYPES = {".pdf": "application/pdf", ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}


def make_server(desk: QuoteDesk, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def _is_local(self) -> bool:
            # Another site can point its own name at 127.0.0.1 to read our data. The browser still sends that name here.
            if self.headers.get("Host", "").rsplit(":", 1)[0].lower() in HOSTS:
                return True
            self.close_connection = True
            self._json(403, {"error": "Open this page at http://127.0.0.1 on this computer."})
            return False

        def do_GET(self) -> None:
            if not self._is_local():
                return
            parts = self.path.split("?")[0].strip("/").split("/")
            if parts == [""]:
                self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            elif parts == ["api", "reader"]:
                self._json(200, {"label": desk.reader.label, "is_ai": desk.reader.is_ai})
            elif parts[0] == "files" and len(parts) == 3:
                try:
                    path = desk.file(parts[1], parts[2])
                except DeskError as e:
                    return self._json(404, {"error": str(e)})
                self._send(200, path.read_bytes(), TYPES[path.suffix], f'inline; filename="{parts[1]}-{path.name}"')
            else:
                self._json(404, {"error": "Not found."})

        def do_POST(self) -> None:
            # Read the message before any answer. Windows drops the answer if we close with unread data.
            try:
                size = max(0, int(self.headers.get("Content-Length", 0)))
            except ValueError:
                size = 0
            data = self.rfile.read(min(size, MAX_READ))
            if not self._is_local():
                return
            # A page on another site cannot send this header, so it cannot press our buttons.
            if self.headers.get("Content-Type") != "application/json":
                return self._json(415, {"error": "Send JSON."})
            try:
                if size > MAX_MESSAGE:
                    return self._json(413, {"error": "The message is too long."})
                body = json.loads(data)
                if self.path == "/api/start":
                    record = desk.start(body["message"])
                elif self.path == "/api/answer":
                    record = desk.answer(body["number"], body["answers"])
                elif self.path == "/api/approve":
                    record = desk.approve(body["number"], body["name"], body["fingerprint"])
                else:
                    return self._json(404, {"error": "Not found."})
            except (DeskError, ReaderError) as e:
                return self._json(400, {"error": str(e), "record": getattr(e, "record", None)})
            except (KeyError, TypeError, ValueError, AttributeError):
                return self._json(400, {"error": "The request is not complete."})
            self._json(200, record)

        def _json(self, status: int, data: dict) -> None:
            self._send(status, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _send(self, status: int, body: bytes, kind: str, disposition: str | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if disposition:
                self.send_header("Content-Disposition", disposition)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args) -> None:
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)
