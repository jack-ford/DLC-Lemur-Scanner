"""MJPEG-over-HTTP streaming shared by the OCR app and the plain camera viewer."""

from __future__ import annotations

import io
import logging
import socketserver
import threading
from http import server
from pathlib import Path
from typing import Callable, Mapping, Optional, Tuple
from urllib.parse import urlsplit

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"

log = logging.getLogger("streaming")

# path -> (content type, function returning the latest bytes or None if not ready)
Snapshots = Mapping[str, Tuple[str, Callable[[], Optional[bytes]]]]


def load_template(name: str) -> bytes:
    return (TEMPLATE_DIR / name).read_bytes()


class FrameBuffer(io.BufferedIOBase):
    """Holds the newest encoded frame and wakes up clients waiting for it.

    It is file-like, so it can also be handed to picamera2's FileOutput.
    """

    def __init__(self) -> None:
        super().__init__()
        self._frame: Optional[bytes] = None
        self._new_frame = threading.Condition()

    def writable(self) -> bool:
        return True

    def write(self, data) -> int:
        with self._new_frame:
            self._frame = bytes(data)
            self._new_frame.notify_all()
        return len(data)

    def wait_for_frame(self) -> bytes:
        with self._new_frame:
            self._new_frame.wait()
            return self._frame


class StreamingServer(socketserver.ThreadingMixIn, server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def make_handler(page: bytes, stream: FrameBuffer, snapshots: Optional[Snapshots] = None):
    """Build a request handler serving `page` at /, `stream` at /stream.mjpg,
    and each entry of `snapshots` as a single image."""
    snapshots = dict(snapshots or {})

    class StreamingHandler(server.BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/":
                self._send_bytes(page, "text/html; charset=utf-8")
            elif path == "/stream.mjpg":
                self._send_stream()
            elif path in snapshots:
                content_type, get_latest = snapshots[path]
                data = get_latest()
                if data is None:
                    self.send_error(503, "No frame yet")
                else:
                    self._send_bytes(data, content_type, no_store=True)
            else:
                self.send_error(404)

        def _send_bytes(self, data: bytes, content_type: str, no_store: bool = False):
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            if no_store:
                self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _send_stream(self):
            self.send_response(200)
            self.send_header("Cache-Control", "no-cache, private")
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=FRAME")
            self.end_headers()
            try:
                while True:
                    frame = stream.wait_for_frame()
                    self.wfile.write(b"--FRAME\r\n")
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Content-Length", str(len(frame)))
                    self.end_headers()
                    self.wfile.write(frame)
                    self.wfile.write(b"\r\n")
            except (BrokenPipeError, ConnectionResetError):
                pass  # client closed the tab

        def log_message(self, *args):
            pass  # keep the terminal quiet

    return StreamingHandler


def serve_until_interrupted(port: int, handler) -> None:
    """Serve HTTP on `port` until Ctrl+C."""
    httpd = StreamingServer(("", port), handler)
    try:
        log.info("Streaming on http://0.0.0.0:%d  (Ctrl+C to stop)", port)
        httpd.serve_forever()
    except KeyboardInterrupt:
        log.info("Stopped by user.")
    finally:
        httpd.server_close()


def setup_logging() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(message)s")
