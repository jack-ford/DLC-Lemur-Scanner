#!/usr/bin/env python3
"""Hardware test: camera only. Serves the live feed, for checking focus and framing.

Run on the Pi, from the repo root:   python3 -m testing.test_camera
Then open:                           http://<pi-ip-address>:<port from config.json>
"""

from core.camera import Camera
from utils.config import load_config
from utils.log import setup_logging
from utils.web import WebApp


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
