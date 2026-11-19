#!/usr/bin/env python3
"""
Minimal live camera stream for Raspberry Pi (works on Pi Zero 2 W).
Run on the Pi:   python3 camera_stream.py
Then open on your laptop:   http://<pi-ip-address>:8000
"""

import io
import socketserver
from http import server
from threading import Condition
from libcamera import Transform

from picamera2 import Picamera2
from picamera2.encoders import MJPEGEncoder
from picamera2.outputs import FileOutput

PORT = 8000
RESOLUTION = (640, 480)  # keep it modest for the Zero 2 W

PAGE = b"""<html><head><title>Pi Camera</title></head>
<body style="margin:0;background:#000;display:flex;justify-content:center">
<img src="/stream.mjpg" style="max-width:100%;height:auto">
</body></html>"""


class StreamingOutput(io.BufferedIOBase):
    """Holds the latest JPEG frame and wakes up waiting clients."""

    def __init__(self):
        self.frame = None
        self.condition = Condition()

    def write(self, buf):
        with self.condition:
            self.frame = buf
            self.condition.notify_all()


class StreamingHandler(server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(PAGE)))
            self.end_headers()
            self.wfile.write(PAGE)
        elif self.path == "/stream.mjpg":
            self.send_response(200)
            self.send_header("Cache-Control", "no-cache, private")
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=FRAME")
            self.end_headers()
            try:
                while True:
                    with output.condition:
                        output.condition.wait()
                        frame = output.frame
                    self.wfile.write(b"--FRAME\r\n")
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Content-Length", str(len(frame)))
                    self.end_headers()
                    self.wfile.write(frame)
                    self.wfile.write(b"\r\n")
            except (BrokenPipeError, ConnectionResetError):
                pass  # client closed the tab
        else:
            self.send_error(404)

    def log_message(self, *args):
        pass  # keep the terminal quiet


class StreamingServer(socketserver.ThreadingMixIn, server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True


picam2 = Picamera2()
config = picam2.create_video_configuration(main={"size": RESOLUTION}, transform=Transform(hflip=1, vflip=1))                  
picam2.configure(config)
picam2.set_controls({"AfMode": 2})

output = StreamingOutput()
picam2.start_recording(MJPEGEncoder(), FileOutput(output))

try:
    print(f"Streaming on http://0.0.0.0:{PORT}  (Ctrl+C to stop)")
    StreamingServer(("", PORT), StreamingHandler).serve_forever()
except KeyboardInterrupt:
    pass
finally:
    picam2.stop_recording()
