#!/usr/bin/env python3
"""actuator + limit switch test, no camera
enter = one cycle, ctrl+c = quit

run from repo root:   python3 -m src.testing.test_actuator
"""

import logging

from src.core.actuator import ActuatorError, LinearActuator
from src.utils.config import load_config
from src.utils.log import setup_logging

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
