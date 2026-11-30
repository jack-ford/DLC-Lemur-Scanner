#!/usr/bin/env python3
"""Camera + OCR: a live stream with recognized digits boxed, plus the
preprocessed image Tesseract sees. No actuator.

Run on the Pi (from the repo root):   python3 -m core.pi_ocr
Then open:       http://<pi-ip-address>:<port from config.json>
"""

from __future__ import annotations

import logging
import threading
from typing import NamedTuple, Optional

import cv2
import numpy as np
import pytesseract

from utils.config import Config, OcrConfig, load_config
from core.pi_camera import create_camera
from utils.streaming import FrameBuffer, load_template, make_handler, serve_until_interrupted, setup_logging

log = logging.getLogger("ocr")

BOX_COLOR = (0, 255, 0)


class TextBox(NamedTuple):
    """A recognized word, in original-frame pixel coordinates."""
    x: int
    y: int
    w: int
    h: int
    text: str


def preprocess(frame: np.ndarray, cfg: OcrConfig) -> np.ndarray:
    """Turn a color frame into a clean black-and-white image for OCR.

    Uses the red channel (dark ink vs. bright orange/pink background) and an
    adaptive threshold so uneven lighting doesn't split the image into
    bright and dark halves the way a single global threshold does.
    """
    red = frame[:, :, 2]
    red = cv2.resize(red, None, fx=cfg.scale, fy=cfg.scale, interpolation=cv2.INTER_CUBIC)
    red = cv2.GaussianBlur(red, (3, 3), 0)
    binary = cv2.adaptiveThreshold(red, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                   cv2.THRESH_BINARY, cfg.threshold_block_size, cfg.threshold_c)
    binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    return cv2.copyMakeBorder(binary, cfg.pad, cfg.pad, cfg.pad, cfg.pad,
                              cv2.BORDER_CONSTANT, value=255)


def run_ocr(binary: np.ndarray, cfg: OcrConfig) -> list[TextBox]:
    """Return the confidently recognized words in a preprocessed image."""
    data = pytesseract.image_to_data(
        binary, config=cfg.tesseract_config, output_type=pytesseract.Output.DICT
    )
    boxes = []
    for i, word in enumerate(data["text"]):
        word = word.strip()
        if word and float(data["conf"][i]) >= cfg.min_confidence:
            # undo the padding and upscaling applied in preprocess()
            boxes.append(TextBox(
                x=(data["left"][i] - cfg.pad) // cfg.scale,
                y=(data["top"][i] - cfg.pad) // cfg.scale,
                w=data["width"][i] // cfg.scale,
                h=data["height"][i] // cfg.scale,
                text=word,
            ))
    return boxes


def draw_boxes(frame: np.ndarray, boxes: list[TextBox]) -> np.ndarray:
    """Return a copy of `frame` with each box and its text drawn on it."""
    annotated = frame.copy()
    for box in boxes:
        cv2.rectangle(annotated, (box.x, box.y), (box.x + box.w, box.y + box.h), BOX_COLOR, 2)
        cv2.putText(annotated, box.text, (box.x, max(box.y - 5, 12)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, BOX_COLOR, 1)
    return annotated


class OcrState:
    """Data handed between the capture thread and the OCR thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._frame: Optional[np.ndarray] = None
        self._boxes: list[TextBox] = []
        self._binary_png: Optional[bytes] = None

    def set_frame(self, frame: np.ndarray) -> None:
        with self._lock:
            self._frame = frame

    def frame(self) -> Optional[np.ndarray]:
        with self._lock:
            return None if self._frame is None else self._frame.copy()

    def set_result(self, boxes: list[TextBox], binary_png: Optional[bytes]) -> None:
        with self._lock:
            self._boxes = boxes
            if binary_png is not None:
                self._binary_png = binary_png

    def boxes(self) -> list[TextBox]:
        with self._lock:
            return list(self._boxes)

    def binary_png(self) -> Optional[bytes]:
        with self._lock:
            return self._binary_png


class OcrService:
    """Owns the camera and the capture/OCR threads, and serves their output."""

    def __init__(self, config: Config, stop_event: threading.Event) -> None:
        self._config = config
        self._stop_event = stop_event
        self._picam2 = create_camera(config.camera, pixel_format="RGB888")
        self._state = OcrState()
        self._stream = FrameBuffer()
        self._threads = [
            threading.Thread(target=self._capture_loop, name="camera", daemon=True),
            threading.Thread(target=self._ocr_loop, name="ocr", daemon=True),
        ]

    def start(self) -> None:
        self._picam2.start()
        for thread in self._threads:
            thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        for thread in self._threads:
            thread.join(timeout=1)
        self._picam2.stop()

    def http_handler(self):
        return make_handler(load_template("ocr.html"), self._stream,
                            {"/binary.png": ("image/png", self._state.binary_png)})

    def _capture_loop(self) -> None:
        """Grab frames, draw the latest OCR boxes, and publish JPEGs to the stream."""
        encode_params = [cv2.IMWRITE_JPEG_QUALITY, self._config.camera.jpeg_quality]
        while not self._stop_event.is_set():
            frame = self._picam2.capture_array()
            self._state.set_frame(frame)
            annotated = draw_boxes(frame, self._state.boxes())
            ok, jpg = cv2.imencode(".jpg", annotated, encode_params)
            if ok:
                self._stream.write(jpg.tobytes())

    def _ocr_loop(self) -> None:
        """OCR the newest frame every `interval_seconds`."""
        cfg = self._config.ocr
        while not self._stop_event.is_set():
            frame = self._state.frame()
            if frame is not None:
                binary = preprocess(frame, cfg)
                boxes = run_ocr(binary, cfg)
                ok, png = cv2.imencode(".png", binary)
                self._state.set_result(boxes, png.tobytes() if ok else None)
                if boxes:
                    log.info("%s", " ".join(box.text for box in boxes))
            self._stop_event.wait(cfg.interval_seconds)


def main() -> None:
    setup_logging()
    config = load_config()
    ocr = OcrService(config, threading.Event())
    ocr.start()
    try:
        serve_until_interrupted(config.server.port, ocr.http_handler())
    finally:
        ocr.stop()


if __name__ == "__main__":
    main()
