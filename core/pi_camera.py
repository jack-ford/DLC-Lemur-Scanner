#!/usr/bin/env python3
"""Camera only: a plain live stream for checking focus and framing.

Run on the Pi (from the repo root):   python3 -m core.pi_camera
Then open:       http://<pi-ip-address>:<port from config.json>
"""

from __future__ import annotations

from typing import Optional

from libcamera import Transform
from picamera2 import Picamera2
from picamera2.encoders import MJPEGEncoder
from picamera2.outputs import FileOutput

from utils.config import CameraConfig, load_config
from utils.streaming import FrameBuffer, load_template, make_handler, serve_until_interrupted, setup_logging


def create_camera(cfg: CameraConfig, pixel_format: Optional[str] = None) -> Picamera2:
    """Return a configured (but not yet started) camera."""
    picam2 = Picamera2()
    main_stream = {"size": cfg.resolution}
    if pixel_format:
        main_stream["format"] = pixel_format
    picam2.configure(picam2.create_video_configuration(
        main=main_stream,
        transform=Transform(hflip=int(cfg.hflip), vflip=int(cfg.vflip)),
    ))
    picam2.set_controls({"AfMode": cfg.autofocus_mode})
    return picam2


def main() -> None:
    setup_logging()
    config = load_config()

    picam2 = create_camera(config.camera)
    stream = FrameBuffer()
    picam2.start_recording(MJPEGEncoder(), FileOutput(stream))
    try:
        serve_until_interrupted(config.server.port,
                                make_handler(load_template("camera.html"), stream))
    finally:
        picam2.stop_recording()


if __name__ == "__main__":
    main()
