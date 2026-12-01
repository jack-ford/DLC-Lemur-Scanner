#!/usr/bin/env python3
"""The rig's control panel: a web page to trigger a scan and see the results.

A scan runs one actuator cycle, then reads the code off the label several times
and records it once enough reads agree.

Run on the Pi, from the repo root:   python3 main.py
Then open on a phone:                http://<pi-ip-address>:<port from config.json>
"""

from __future__ import annotations

import logging
import re
import threading
from collections import Counter
from contextlib import ExitStack
from http import HTTPStatus
from typing import Optional

from core import ocr
from core.actuator import ActuatorError, LinearActuator
from core.camera import Camera
from core.history import Detection, DetectionHistory
from core.names import MAX_NAME_LENGTH, NameBook
from utils.config import Config, load_config
from utils.log import setup_logging
from utils.web import Request, Response, WebApp, json_response

log = logging.getLogger("main")


class ScanController:
    """Runs one scan at a time in the background and reports its progress."""

    def __init__(self, config: Config, camera: Camera, actuator: LinearActuator,
                 history: DetectionHistory, names: NameBook) -> None:
        self._config = config
        self._names = names
        self._camera = camera
        self._actuator = actuator
        self._history = history
        self._cancel = threading.Event()
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self._busy = False
        self._status = "Ready"
        self._current: Optional[Detection] = None  # result of the last scan since startup
        self._scan_id = 0
        self._attempts: list[ocr.Reading] = []  # reads from the latest scan, for debugging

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
            "names_version": self._names.version,
            "max_name_length": MAX_NAME_LENGTH,
        }

    def debug_report(self) -> dict:
        """What every read in the latest scan analysed and what it found."""
        cfg = self._config.reader
        with self._lock:
            scan_id, busy, attempts = self._scan_id, self._busy, list(self._attempts)
        return {
            "scan_id": scan_id,
            "busy": busy,  # True means more attempts may still be added
            "settings": {
                "threshold_block_px": cfg.threshold_block_px,
                "threshold_offset": cfg.threshold_offset,
                "dot_join_px": cfg.dot_join_px,
                "char_height_px": [cfg.min_char_height_px, cfg.max_char_height_px],
                "min_glyph_match": cfg.min_glyph_match,
                "min_glyph_margin": cfg.min_glyph_margin,
                "skew": [reading.skew_degrees for reading in attempts],
                "code_pattern": cfg.code_pattern,
                "required_matches": self._config.scan.required_matches,
            },
            "attempts": [
                {
                    "code": reading.code,
                    "width": reading.image.shape[1],
                    "height": reading.image.shape[0],
                    "lines": [
                        {
                            "text": line.text,
                            "glyphs": [{"char": g.char, "match": g.match, "runner_up": g.runner_up,
                                        "margin": g.margin, "accepted": g.accepted}
                                       for g in line.glyphs],
                        }
                        for line in reading.lines
                    ],
                }
                for reading in attempts
            ],
        }

    def debug_image(self, scan_id: int, attempt: int) -> Optional[bytes]:
        """PNG of exactly what one read analysed, or None if it's gone."""
        with self._lock:
            if scan_id != self._scan_id or not 0 <= attempt < len(self._attempts):
                return None
            image = self._attempts[attempt].image
        return ocr.encode_png(image)

    def clear_history(self) -> None:
        """Delete the history, and the code on the Scan screen with it."""
        self._history.clear()
        with self._lock:
            self._current = None
            if not self._busy:
                self._status = "Ready"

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
        attempts, required = self._config.scan.read_attempts, self._config.scan.required_matches
        votes: Counter[str] = Counter()
        for attempt in range(1, attempts + 1):
            reading = ocr.read(self._camera.capture(), self._config.reader)
            with self._lock:
                self._attempts.append(reading)
            if reading.code:
                votes[reading.code] += 1
                if votes[reading.code] >= required:
                    log.info("Detected %s (%d of %d reads)", reading.code, required, attempt)
                    return self._history.add(reading.code), "Ready"

        if votes:
            code, count = votes.most_common(1)[0]
            log.info("Unsure: best read %s only %d of %d times", code, count, attempts)
            return None, f"Unsure: read {code} only {count} of {attempts} times"
        log.info("No code detected after %d reads", attempts)
        return None, "No code detected"


def create_app(config: Config, controller: ScanController, camera: Camera,
               history: DetectionHistory, names: NameBook) -> WebApp:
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

    def post_clear_history(request: Request) -> Response:
        controller.clear_history()
        return json_response({"version": history.version, "entries": []})

    app.post("/api/history/clear", post_clear_history)
    app.get("/api/debug", get_debug)
    app.get("/api/debug/image", get_debug_image)

    code_pattern = re.compile(config.reader.code_pattern)

    def get_names(request: Request) -> Response:
        return json_response({"version": names.version, "names": names.all()})

    def post_name(request: Request) -> Response:
        """Body: {"code": "<ID>", "name": "<name>"}. A blank name removes it."""
        try:
            data = request.json()
            code, name = data["code"], data.get("name") or ""
            if not isinstance(code, str) or not isinstance(name, str):
                raise TypeError
        except (ValueError, KeyError, TypeError, AttributeError):
            return json_response({"error": 'Needs {"code": "...", "name": "..."}'},
                                 HTTPStatus.BAD_REQUEST)
        if not code_pattern.fullmatch(code):
            return json_response({"error": f"{code!r} isn't a valid ID."}, HTTPStatus.BAD_REQUEST)
        saved = names.set(code, name)
        if saved:
            log.info("Named %s %r", code, saved)
        else:
            log.info("Removed name for %s", code)
        return json_response({"version": names.version, "code": code, "name": saved})

    app.get("/api/names", get_names)
    app.post("/api/names", post_name)
    return app


def main() -> None:
    setup_logging()
    config = load_config()

    with ExitStack() as stack:
        camera = stack.enter_context(Camera(config.camera))
        actuator = stack.enter_context(LinearActuator(config.actuator))
        history = DetectionHistory(config.history.file, config.history.max_entries)
        names = NameBook(config.names.file)
        controller = ScanController(config, camera, actuator, history, names)
        stack.callback(controller.shutdown)  # runs first: stop the motor before closing hardware

        app = create_app(config, controller, camera, history, names)
        app.serve_until_interrupted(config.server.port)


if __name__ == "__main__":
    main()
