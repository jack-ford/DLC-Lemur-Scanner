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
from utils.web import Request, Response, WebApp, json_response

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
        self._scan_id = 0
        self._attempts: list[ocr.OcrResult] = []  # OCR reads from the latest scan, for debugging

    def start_scan(self) -> bool:
        """Start a scan in the background. Returns False if one is already running."""
        with self._lock:
            if self._busy:
                return False
            self._busy = True
            self._status = "Moving actuator…"
            self._scan_id += 1
            self._attempts = []
            self._thread = threading.Thread(target=self._run_scan, name="scan", daemon=True)
            self._thread.start()
        return True

    def state(self) -> dict:
        with self._lock:
            busy, status, current, scan_id = (self._busy, self._status, self._current,
                                              self._scan_id)
        return {
            "busy": busy,
            "status": status,
            "current": current.to_dict() if current else None,
            "scan_id": scan_id,
            "history_version": self._history.version,
        }

    def debug_report(self) -> dict:
        """What every OCR read in the latest scan was given and what it found."""
        cfg = self._config.ocr
        with self._lock:
            scan_id, busy, attempts = self._scan_id, self._busy, list(self._attempts)
        return {
            "scan_id": scan_id,
            "busy": busy,  # True means more attempts may still be added

            "settings": {
                "threshold": cfg.threshold,
                "scale": cfg.scale,
                "min_confidence": cfg.min_confidence,
                "tesseract_config": cfg.tesseract_config,
            },
            "attempts": [
                {
                    "text": result.text,
                    "width": result.image.shape[1],
                    "height": result.image.shape[0],
                    "words": [
                        {"text": word.text, "confidence": round(word.confidence, 1),
                         "accepted": word.confidence >= result.min_confidence}
                        for word in result.words
                    ],
                }
                for result in attempts
            ],
        }

    def debug_image(self, scan_id: int, attempt: int) -> Optional[bytes]:
        """PNG of exactly what Tesseract read on one attempt, or None if it's gone."""
        with self._lock:
            if scan_id != self._scan_id or not 0 <= attempt < len(self._attempts):
                return None
            image = self._attempts[attempt].image
        return ocr.encode_png(image)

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
            with self._lock:
                self._attempts.append(result)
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

    def get_state(request: Request) -> Response:
        return json_response(controller.state())

    def get_history(request: Request) -> Response:
        return json_response({
            "version": history.version,
            "entries": [d.to_dict() for d in history.entries()],
        })

    def post_scan(request: Request) -> Response:
        if not controller.start_scan():
            return json_response({"error": "A scan is already running."}, HTTPStatus.CONFLICT)
        return json_response(controller.state(), HTTPStatus.ACCEPTED)

    def get_debug(request: Request) -> Response:
        return json_response(controller.debug_report())

    def get_debug_image(request: Request) -> Response:
        try:
            scan_id, attempt = int(request.query["scan"]), int(request.query["attempt"])
        except (KeyError, ValueError):
            return json_response({"error": "Needs ?scan=<id>&attempt=<n>"},
                                 HTTPStatus.BAD_REQUEST)
        png = controller.debug_image(scan_id, attempt)
        if png is None:
            return json_response({"error": "That image is no longer available."},
                                 HTTPStatus.NOT_FOUND)
        return Response(png, "image/png")

    app.get("/api/state", get_state)
    app.get("/api/history", get_history)
    app.post("/api/scan", post_scan)
    app.get("/api/debug", get_debug)
    app.get("/api/debug/image", get_debug_image)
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
