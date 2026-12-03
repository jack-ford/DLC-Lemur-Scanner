"""pi camera capture + live jpeg feed"""

from __future__ import annotations

import logging
import threading
import time
from typing import Optional

import cv2
import numpy as np
from libcamera import Transform
from picamera2 import Picamera2

from src.utils.config import CameraConfig
from src.utils.web import FrameBuffer

log = logging.getLogger("camera")


class Camera:
    """background capture thread

    capture() for processing, feed for live view (only encodes when someone's watching)
    """

    def __init__(self, cfg: CameraConfig) -> None:
        self._cfg = cfg
        self._picam2 = Picamera2()
        self._picam2.configure(self._picam2.create_video_configuration(
            main={"size": cfg.resolution, "format": "RGB888"},
            transform=Transform(hflip=int(cfg.hflip), vflip=int(cfg.vflip)),
        ))
        self._picam2.set_controls({"AfMode": cfg.autofocus_mode})

        self.feed = FrameBuffer()
        self._frame: Optional[np.ndarray] = None
        self._frame_seq = 0
        self._new_frame = threading.Condition()
        self._running = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def __enter__(self) -> "Camera":
        self.start()
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def start(self) -> None:
        self._picam2.start()
        self._running.set()
        self._thread = threading.Thread(target=self._capture_loop, name="camera", daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._running.clear()
        if self._thread is not None:
            self._thread.join(timeout=2)
        self._picam2.stop()
        self._picam2.close()

    def capture(self, timeout: float = 2.0) -> np.ndarray:
        """next fresh frame, never a stale one"""
        with self._new_frame:
            seq = self._frame_seq
            if not self._new_frame.wait_for(lambda: self._frame_seq != seq, timeout):
                raise TimeoutError("Camera produced no frame.")
            return self._frame.copy()

    def _capture_loop(self) -> None:
        min_feed_interval = 1.0 / self._cfg.stream_max_fps
        encode_params = [cv2.IMWRITE_JPEG_QUALITY, self._cfg.jpeg_quality]
        next_feed_time = 0.0
        try:
            while self._running.is_set():
                frame = self._picam2.capture_array()
                with self._new_frame:
                    self._frame = frame
                    self._frame_seq += 1
                    self._new_frame.notify_all()

                now = time.monotonic()
                if self.feed.has_viewers and now >= next_feed_time:
                    next_feed_time = now + min_feed_interval
                    ok, jpeg = cv2.imencode(".jpg", frame, encode_params)
                    if ok:
                        self.feed.publish(jpeg.tobytes())
        except Exception:
            log.exception("Camera capture stopped")
