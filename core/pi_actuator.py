#!/usr/bin/env python3
"""Actuator only: press Enter to extend until the limit switch is hit,
then retract. No camera.

Run on the Pi (from the repo root):   python3 -m core.pi_actuator
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Optional

from gpiozero import Button, DigitalOutputDevice, PWMOutputDevice

from utils.config import ActuatorConfig, load_config
from utils.streaming import setup_logging

log = logging.getLogger("actuator")


class LinearActuator:
    """Drives one actuator through ENA (PWM speed) and IN1/IN2 (direction),
    with a limit switch at the end of the extend stroke."""

    def __init__(self, cfg: ActuatorConfig) -> None:
        self.config = cfg
        pins = cfg.pins
        self._ena = PWMOutputDevice(cfg.pin(pins.ena), frequency=cfg.pwm_frequency,
                                    initial_value=0)
        self._in1 = DigitalOutputDevice(cfg.pin(pins.in1), initial_value=False)
        self._in2 = DigitalOutputDevice(cfg.pin(pins.in2), initial_value=False)
        self._limit = Button(cfg.pin(pins.limit), pull_up=True)

    @property
    def at_limit(self) -> bool:
        return self._limit.is_pressed

    def extend(self, speed: Optional[float] = None) -> None:
        self._drive(forward=True, speed=speed)

    def retract(self, speed: Optional[float] = None) -> None:
        self._drive(forward=False, speed=speed)

    def stop(self) -> None:
        self._ena.value = 0
        self._in1.off()
        self._in2.off()

    def close(self) -> None:
        self.stop()
        for device in (self._limit, self._ena, self._in1, self._in2):
            device.close()

    def _drive(self, forward: bool, speed: Optional[float]) -> None:
        self.stop()  # never switch direction while powered
        self._in1.value = forward
        self._in2.value = not forward
        self._ena.value = self.config.speed if speed is None else speed


def run_cycle(actuator: LinearActuator, stop_event: threading.Event) -> None:
    """Extend until the limit switch is hit, pause, then retract.

    Raises TimeoutError if the switch isn't reached in time. Returns early,
    with the motor stopped, as soon as `stop_event` is set.
    """
    cfg = actuator.config
    if actuator.at_limit:
        log.warning("Switch is already pressed. Release it before starting.")
        return

    log.info("Extending...")
    deadline = time.monotonic() + cfg.max_extend_seconds
    actuator.extend()
    try:
        while not actuator.at_limit:
            if time.monotonic() >= deadline:
                raise TimeoutError("Switch not reached: actuator stopped.")
            if stop_event.wait(cfg.limit_poll_seconds):
                return
    finally:
        actuator.stop()
    log.info("Limit reached. Stopped.")

    if stop_event.wait(cfg.reverse_pause_seconds):
        return

    log.info("Retracting...")
    actuator.retract()
    try:
        stop_event.wait(cfg.retract_seconds)
    finally:
        actuator.stop()
    log.info("Cycle complete.")


def run_on_keypress(actuator: LinearActuator, stop_event: threading.Event) -> None:
    """Run one cycle each time Enter is pressed, until `stop_event` is set."""
    while not stop_event.is_set():
        try:
            input("Press Enter to start one cycle. Ctrl+C stops the program.\n")
        except EOFError:  # no terminal attached (e.g. run as a service)
            log.warning("No keyboard input available; actuator disabled.")
            break
        if stop_event.is_set():
            break
        try:
            run_cycle(actuator, stop_event)
        except TimeoutError as error:
            log.error("%s", error)
    actuator.stop()


def main() -> None:
    setup_logging()
    actuator = LinearActuator(load_config().actuator)
    try:
        run_on_keypress(actuator, threading.Event())
    except KeyboardInterrupt:
        log.info("Stopped by user.")
    finally:
        actuator.close()  # make sure the motor is off when the script exits


if __name__ == "__main__":
    main()
