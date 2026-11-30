#!/usr/bin/env python3
"""Hardware test: camera + code reader, no actuator. Re-reads the camera
continuously and shows the live feed with each character boxed (green =
matched the font, red = didn't), plus the ink mask the reader analysed.

Run on the Pi, from the repo root:   python3 -m testing.test_ocr
Then open:                           http://<pi-ip-address>:<port from config.json>
"""

import logging
import threading
from typing import Optional

import cv2

from core import ocr
from core.camera import Camera
from utils.config import Config, load_config
from utils.log import setup_logging
from utils.web import FrameBuffer, WebApp

log = logging.getLogger("test_ocr")


class ReaderPreview:
    """Reads on a timer and publishes an annotated copy of the camera feed."""

    def __init__(self, config: Config, camera: Camera, stop_event: threading.Event) -> None:
        self._config = config
        self._camera = camera
        self._stop_event = stop_event
        self.annotated_feed = FrameBuffer()
        self._lock = threading.Lock()
        self._reading: Optional[ocr.Reading] = None
        self._preprocessed_png: Optional[bytes] = None

    def preprocessed_png(self) -> Optional[bytes]:
        with self._lock:
            return self._preprocessed_png

    def start(self) -> None:
        threading.Thread(target=self._annotate_loop, name="annotate", daemon=True).start()
        threading.Thread(target=self._read_loop, name="reader", daemon=True).start()

    def _annotate_loop(self) -> None:
        params = [cv2.IMWRITE_JPEG_QUALITY, self._config.camera.jpeg_quality]
        while not self._stop_event.is_set():
            frame = self._camera.capture()
            with self._lock:
                reading = self._reading
            annotated = ocr.annotate(frame, reading) if reading else frame
            ok, jpeg = cv2.imencode(".jpg", annotated, params)
            if ok:
                self.annotated_feed.publish(jpeg.tobytes())

    def _read_loop(self) -> None:
        cfg = self._config.reader
        while not self._stop_event.is_set():
            reading = ocr.read(self._camera.capture(), cfg)
            png = ocr.encode_png(reading.image)
            with self._lock:
                self._reading = reading
                self._preprocessed_png = png
            lines = " / ".join(line.text for line in reading.lines) or "no characters"
            log.info("%s%s", lines, f"  ->  code {reading.code}" if reading.code else "")
            self._stop_event.wait(cfg.preview_interval_seconds)


def main() -> None:
    setup_logging()
    config = load_config()
    stop_event = threading.Event()

    with Camera(config.camera) as camera:
        preview = ReaderPreview(config, camera, stop_event)
        preview.start()

        app = WebApp()
        app.page("/", "ocr.html")
        app.stream("/stream.mjpg", preview.annotated_feed)
        app.image("/preprocessed.png", "image/png", preview.preprocessed_png)
        try:
            app.serve_until_interrupted(config.server.port)
        finally:
            stop_event.set()


if __name__ == "__main__":
    main()
