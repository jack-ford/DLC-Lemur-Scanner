#!/usr/bin/env python3
"""The rig's control panel: a web page to trigger a scan and see the results.

A scan runs one actuator cycle, then reads the code with OCR and records it.

Run on the Pi, from the repo root:   python3 main.py
Then open on a phone:                http://<pi-ip-address>:<port from config.json>
"""

from __future__ import annotations

import logging
import threading
from contextlib import ExitStack
from http import HTTPStatus
from typing import Optional

from core import ocr
from core.actuator import ActuatorError, LinearActuator
from core.camera import Camera
from core.history import Detection, DetectionHistory
from utils.config import Config, load_config
from utils.log import setup_logging
from utils.web import Response, WebApp, json_response

log = logging.getLogger("main")


class ScanController:
    """Runs one scan at a time in the background and reports its progress."""

    def __init__(self, config: Config, camera: Camera, actuator: LinearActuator,
                 history: DetectionHistory) -> None:
        self._config = config
        self._camera = camera
        self._actuator = actuator
        self._history = history
        self._cancel = threading.Event()
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._busy = False
        self._status = "Ready"
        self._current: Optional[Detection] = history.latest()  # result of the last scan

    def start_scan(self) -> bool:
        """Start a scan in the background. Returns False if one is already running."""
        with self._lock:
            if self._busy:
                return False
            self._busy = True
            self._status = "Moving actuator…"
            self._thread = threading.Thread(target=self._run_scan, name="scan", daemon=True)
            self._thread.start()
        return True

    def state(self) -> dict:
        with self._lock:
            busy, status, current = self._busy, self._status, self._current
        return {
            "busy": busy,
            "status": status,
            "current": current.to_dict() if current else None,
            "history_version": self._history.version,
        }

    def shutdown(self) -> None:
        """Cancel any running scan and wait for the motor to stop."""
        self._cancel.set()
        if self._thread is not None:
            self._thread.join(timeout=2)

    def _set_status(self, status: str) -> None:
        with self._lock:
            self._status = status

    def _run_scan(self) -> None:
        detection = None
        try:
            detection, status = self._scan()
        except ActuatorError as error:
            status = str(error)
        except Exception:
            log.exception("Scan failed")
            status = "Scan failed. Check the Pi's terminal."
        with self._lock:
            self._busy = False
            self._status = status
            self._current = detection

    def _scan(self) -> tuple[Optional[Detection], str]:
        if not self._actuator.run_cycle(self._cancel):
            return None, "Cancelled"

        self._set_status("Reading code…")
        attempts = self._config.scan.ocr_attempts
        for attempt in range(1, attempts + 1):
            result = ocr.read(self._camera.capture(), self._config.ocr)
            if result.text:
                log.info("Detected %s (attempt %d of %d)", result.text, attempt, attempts)
                return self._history.add(result.text), "Ready"
        log.info("No code detected after %d attempts", attempts)
        return None, "No code detected"


def create_app(controller: ScanController, camera: Camera, history: DetectionHistory) -> WebApp:
    app = WebApp()
    app.page("/", "index.html")
    app.static_files()
    app.stream("/stream.mjpg", camera.feed)

    def get_state() -> Response:
        return json_response(controller.state())

    def get_history() -> Response:
        return json_response({
            "version": history.version,
            "entries": [d.to_dict() for d in history.entries()],
        })

    def post_scan() -> Response:
        if not controller.start_scan():
            return json_response({"error": "A scan is already running."}, HTTPStatus.CONFLICT)
        return json_response(controller.state(), HTTPStatus.ACCEPTED)

    app.get("/api/state", get_state)
    app.get("/api/history", get_history)
    app.post("/api/scan", post_scan)
    return app


def main() -> None:
    setup_logging()
    config = load_config()

    with ExitStack() as stack:
        camera = stack.enter_context(Camera(config.camera))
        actuator = stack.enter_context(LinearActuator(config.actuator))
        history = DetectionHistory(config.history.file, config.history.max_entries)
        controller = ScanController(config, camera, actuator, history)
        stack.callback(controller.shutdown)  # runs first: stop the motor before closing hardware

        create_app(controller, camera, history).serve_until_interrupted(config.server.port)


if __name__ == "__main__":
    main()
