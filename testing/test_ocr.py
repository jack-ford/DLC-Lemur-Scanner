#!/usr/bin/env python3
"""Hardware test: camera + OCR, no actuator. Re-reads the camera continuously and
shows the live feed with recognized digits boxed, plus what Tesseract sees.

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


class OcrPreview:
    """Runs OCR on a timer and publishes an annotated copy of the camera feed."""

    def __init__(self, config: Config, camera: Camera, stop_event: threading.Event) -> None:
        self._config = config
        self._camera = camera
        self._stop_event = stop_event
        self.annotated_feed = FrameBuffer()
        self._lock = threading.Lock()
        self._result: Optional[ocr.OcrResult] = None
        self._preprocessed_png: Optional[bytes] = None

    def preprocessed_png(self) -> Optional[bytes]:
        with self._lock:
            return self._preprocessed_png

    def start(self) -> None:
        threading.Thread(target=self._annotate_loop, name="annotate", daemon=True).start()
        threading.Thread(target=self._ocr_loop, name="ocr", daemon=True).start()

    def _annotate_loop(self) -> None:
        params = [cv2.IMWRITE_JPEG_QUALITY, self._config.camera.jpeg_quality]
        while not self._stop_event.is_set():
            frame = self._camera.capture()
            with self._lock:
                boxes = self._result.boxes if self._result else []
            ok, jpeg = cv2.imencode(".jpg", ocr.draw_boxes(frame, boxes), params)
            if ok:
                self.annotated_feed.publish(jpeg.tobytes())

    def _ocr_loop(self) -> None:
        while not self._stop_event.is_set():
            result = ocr.read(self._camera.capture(), self._config.ocr)
            ok, png = cv2.imencode(".png", result.image)
            with self._lock:
                self._result = result
                if ok:
                    self._preprocessed_png = png.tobytes()
            if result.text:
                log.info("%s", result.text)
            self._stop_event.wait(self._config.ocr.interval_seconds)


def main() -> None:
    setup_logging()
    config = load_config()
    stop_event = threading.Event()

    with Camera(config.camera) as camera:
        preview = OcrPreview(config, camera, stop_event)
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
