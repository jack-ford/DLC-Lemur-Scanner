#!/usr/bin/env python3
"""camera only test, live feed for focus/framing

run from repo root:   python3 -m src.testing.test_camera
open:                 http://<pi-ip>:<port from config.json>
"""

from src.core.camera import Camera
from src.utils.config import load_config
from src.utils.log import setup_logging
from src.utils.web import WebApp


def main() -> None:
    setup_logging()
    config = load_config()

    with Camera(config.camera) as camera:
        app = WebApp()
        app.page("/", "camera.html")
        app.stream("/stream.mjpg", camera.feed)
        app.serve_until_interrupted(config.server.port)


if __name__ == "__main__":
    main()
