#!/usr/bin/env python3
"""Full rig: camera + OCR web stream, with the actuator running alongside.

Run on the Pi:   python3 main.py
Then open:       http://<pi-ip-address>:<port from config.json>
Press Enter in the terminal to run one actuator cycle.
"""

from __future__ import annotations

import threading

from core.pi_actuator import LinearActuator, run_on_keypress
from core.pi_ocr import OcrService
from utils.config import load_config
from utils.streaming import serve_until_interrupted, setup_logging


def main() -> None:
    setup_logging()
    config = load_config()
    stop_event = threading.Event()

    ocr = OcrService(config, stop_event)
    actuator = LinearActuator(config.actuator)
    actuator_thread = threading.Thread(target=run_on_keypress, name="actuator",
                                       args=(actuator, stop_event), daemon=True)

    ocr.start()
    actuator_thread.start()
    try:
        serve_until_interrupted(config.server.port, ocr.http_handler())
    finally:
        stop_event.set()
        actuator.stop()  # cut motor power before anything else
        actuator_thread.join(timeout=1)
        actuator.close()
        ocr.stop()


if __name__ == "__main__":
    main()
