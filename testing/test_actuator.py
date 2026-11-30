#!/usr/bin/env python3
"""Hardware test: actuator and limit switch only, no camera.
Press Enter to run one cycle; Ctrl+C to quit.

Run on the Pi, from the repo root:   python3 -m testing.test_actuator
"""

import logging

from core.actuator import ActuatorError, LinearActuator
from utils.config import load_config
from utils.log import setup_logging

log = logging.getLogger("test_actuator")


def main() -> None:
    setup_logging()
    with LinearActuator(load_config().actuator) as actuator:
        try:
            while True:
                input("Press Enter to start one cycle. Ctrl+C stops the program.\n")
                try:
                    actuator.run_cycle()
                except ActuatorError as error:
                    log.error("%s", error)
        except (KeyboardInterrupt, EOFError):
            log.info("Stopped.")


if __name__ == "__main__":
    main()
