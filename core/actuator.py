"""Linear actuator with a limit switch at the end of its extend stroke."""

from __future__ import annotations

import logging
import threading
import time
from typing import Optional

from gpiozero import Button, DigitalOutputDevice, PWMOutputDevice

from utils.config import ActuatorConfig

log = logging.getLogger("actuator")


class ActuatorError(RuntimeError):
    """A cycle couldn't start or finish; the motor has been stopped."""


class LinearActuator:
    """Drives one actuator through ENA (PWM speed) and IN1/IN2 (direction)."""

    def __init__(self, cfg: ActuatorConfig) -> None:
        self.config = cfg
        pins = cfg.pins
        self._ena = PWMOutputDevice(cfg.pin(pins.ena), frequency=cfg.pwm_frequency,
                                    initial_value=0)
        self._in1 = DigitalOutputDevice(cfg.pin(pins.in1), initial_value=False)
        self._in2 = DigitalOutputDevice(cfg.pin(pins.in2), initial_value=False)
        self._limit = Button(cfg.pin(pins.limit), pull_up=True)
        self._cycle_lock = threading.Lock()

    def __enter__(self) -> "LinearActuator":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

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

    def run_cycle(self, cancel: Optional[threading.Event] = None) -> bool:
        """Extend until the limit switch is hit, pause, then retract.

        Returns True when the cycle finished, or False if `cancel` was set
        part-way (the motor is stopped either way). Raises ActuatorError if a
        cycle is already running, the switch is already pressed, or the switch
        isn't reached within max_extend_seconds.
        """
        if not self._cycle_lock.acquire(blocking=False):
            raise ActuatorError("The actuator is already running.")
        try:
            return self._run_cycle(cancel or threading.Event())
        finally:
            self.stop()
            self._cycle_lock.release()

    def _run_cycle(self, cancel: threading.Event) -> bool:
        cfg = self.config
        if self.at_limit:
            raise ActuatorError("Limit switch is already pressed. Release it first.")

        log.info("Extending...")
        deadline = time.monotonic() + cfg.max_extend_seconds
        self.extend()
        while not self.at_limit:
            if time.monotonic() >= deadline:
                raise ActuatorError("Limit switch not reached. Actuator stopped.")
            if cancel.wait(cfg.limit_poll_seconds):
                return False
        self.stop()
        log.info("Limit reached.")

        if cancel.wait(cfg.reverse_pause_seconds):
            return False

        log.info("Retracting...")
        self.retract()
        if cancel.wait(cfg.retract_seconds):
            return False
        self.stop()
        log.info("Cycle complete.")
        return True

    def _drive(self, forward: bool, speed: Optional[float]) -> None:
        self.stop()  # never switch direction while powered
        self._in1.value = forward
        self._in2.value = not forward
        self._ena.value = self.config.speed if speed is None else speed
