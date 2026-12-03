"""stdlib http server: pages, static files, json routes, mjpeg streams"""

from __future__ import annotations

import json
import logging
import mimetypes
import socketserver
import threading
from contextlib import closing
from dataclasses import dataclass
from http import HTTPStatus, server
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, Mapping, Optional, Tuple
from urllib.parse import parse_qsl, urlsplit

from .paths import STATIC_DIR

log = logging.getLogger("web")

MAX_BODY_BYTES = 64 * 1024  # bodies are tiny json, cap it

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
}


@dataclass(frozen=True)
class Request:
    path: str
    query: Mapping[str, str]  # last value wins on repeats
    body: bytes = b""

    def json(self) -> Any:
        """parse body as json, ValueError if bad"""
        return json.loads(self.body.decode("utf-8") or "null")


@dataclass(frozen=True)
class Response:
    body: bytes
    content_type: str
    status: int = HTTPStatus.OK


def html_response(body: bytes) -> Response:
    return Response(body, CONTENT_TYPES[".html"])


def json_response(data: Any, status: int = HTTPStatus.OK) -> Response:
    return Response(json.dumps(data).encode("utf-8"), "application/json", status)


def load_page(name: str) -> bytes:
    """html page from static/"""
    return (STATIC_DIR / name).read_bytes()


class FrameBuffer:
    """latest jpeg frame, shared by all viewers"""

    def __init__(self) -> None:
        self._frame: Optional[bytes] = None
        self._seq = 0
        self._viewers = 0
        self._changed = threading.Condition()

    @property
    def has_viewers(self) -> bool:
        """lets producers skip encoding when nobody is watching"""
        return self._viewers > 0

    def publish(self, jpeg: bytes) -> None:
        with self._changed:
            self._frame = jpeg
            self._seq += 1
            self._changed.notify_all()

    def frames(self, idle_timeout: float = 5.0) -> Iterator[bytes]:
        """yield new frames, counts as a viewer until closed"""
        with self._changed:
            self._viewers += 1
            seen = self._seq
        try:
            while True:
                with self._changed:
                    if not self._changed.wait_for(lambda: self._seq != seen, idle_timeout):
                        continue
                    seen, frame = self._seq, self._frame
                yield frame
        finally:
            with self._changed:
                self._viewers -= 1


RouteHandler = Callable[[Request], Response]


class WebApp:
    def __init__(self) -> None:
        self._routes: Dict[Tuple[str, str], RouteHandler] = {}
        self._streams: Dict[str, FrameBuffer] = {}

    def get(self, path: str, handler: RouteHandler) -> None:
        self._routes[("GET", path)] = handler

    def post(self, path: str, handler: RouteHandler) -> None:
        self._routes[("POST", path)] = handler

    def page(self, path: str, filename: str) -> None:
        """serve static html page at path"""
        body = load_page(filename)
        self.get(path, lambda request: html_response(body))

    def image(self, path: str, content_type: str, latest: Callable[[], Optional[bytes]]) -> None:
        """serve latest() bytes, 503 until ready"""
        def handler(request: Request) -> Response:
            data = latest()
            if data is None:
                return json_response({"error": "Not ready yet"}, HTTPStatus.SERVICE_UNAVAILABLE)
            return Response(data, content_type)
        self.get(path, handler)

    def stream(self, path: str, buffer: FrameBuffer) -> None:
        self._streams[path] = buffer

    def static_files(self, directory: Path = STATIC_DIR, prefix: str = "/static/") -> None:
        """serve non html files in directory, read once at startup"""
        for file in sorted(directory.iterdir()):
            if file.is_file() and file.suffix != ".html":
                content_type = (CONTENT_TYPES.get(file.suffix)
                                or mimetypes.guess_type(file.name)[0]
                                or "application/octet-stream")
                response = Response(file.read_bytes(), content_type)
                self.get(prefix + file.name, lambda request, r=response: r)

    def serve_until_interrupted(self, port: int) -> None:
        """serve until ctrl+c"""
        httpd = _ThreadingHTTPServer(("", port), self._make_handler())
        try:
            log.info("Serving on http://0.0.0.0:%d  (Ctrl+C to stop)", port)
            httpd.serve_forever()
        except KeyboardInterrupt:
            log.info("Stopped by user.")
        finally:
            httpd.server_close()

    def _make_handler(self):
        routes, streams = self._routes, self._streams
        known_paths = {path for _, path in routes}

        class RequestHandler(server.BaseHTTPRequestHandler):
            def do_GET(self):
                self._dispatch("GET")

            def do_POST(self):
                length = min(int(self.headers.get("Content-Length") or 0), MAX_BODY_BYTES)
                self._dispatch("POST", self.rfile.read(length) if length else b"")

            def _dispatch(self, method: str, body: bytes = b"") -> None:
                url = urlsplit(self.path)
                path = url.path
                if method == "GET" and path in streams:
                    self._send_stream(streams[path])
                    return

                handler = routes.get((method, path))
                if handler is None:
                    status = (HTTPStatus.METHOD_NOT_ALLOWED if path in known_paths
                              else HTTPStatus.NOT_FOUND)
                    self._send(json_response({"error": status.phrase}, status))
                    return
                try:
                    response = handler(Request(path=path, query=dict(parse_qsl(url.query)),
                                               body=body))
                except Exception:
                    log.exception("Error handling %s %s", method, path)
                    response = json_response({"error": "Internal server error"},
                                             HTTPStatus.INTERNAL_SERVER_ERROR)
                self._send(response)

            def _send(self, response: Response) -> None:
                try:
                    self.send_response(response.status)
                    self.send_header("Content-Type", response.content_type)
                    self.send_header("Content-Length", str(len(response.body)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(response.body)
                except (BrokenPipeError, ConnectionResetError):
                    pass

            def _send_stream(self, buffer: FrameBuffer) -> None:
                self.send_response(HTTPStatus.OK)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=FRAME")
                self.end_headers()
                with closing(buffer.frames()) as frames:
                    try:
                        for frame in frames:
                            self.wfile.write(b"--FRAME\r\n")
                            self.send_header("Content-Type", "image/jpeg")
                            self.send_header("Content-Length", str(len(frame)))
                            self.end_headers()
                            self.wfile.write(frame)
                            self.wfile.write(b"\r\n")
                    except (BrokenPipeError, ConnectionResetError):
                        pass  # client left

            def log_message(self, *args):
                pass  # quiet

        return RequestHandler


class _ThreadingHTTPServer(socketserver.ThreadingMixIn, server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True
