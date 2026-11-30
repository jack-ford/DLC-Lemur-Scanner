"""Typed access to the settings in config.json."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Union

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"

PinId = Union[int, str]


@dataclass(frozen=True)
class ServerConfig:
    port: int


@dataclass(frozen=True)
class CameraConfig:
    resolution: tuple[int, int]
    hflip: bool
    vflip: bool
    autofocus_mode: int
    jpeg_quality: int


@dataclass(frozen=True)
class OcrConfig:
    interval_seconds: float
    min_confidence: float      # ignore words Tesseract is less sure about (0-100)
    scale: int                 # upscale factor so digits are ~30-40 px tall
    pad: int                   # white border so text never touches the edge
    threshold_block_size: int  # adaptive threshold neighbourhood (odd, px)
    threshold_c: int           # adaptive threshold offset
    tesseract_config: str


@dataclass(frozen=True)
class ActuatorPins:
    ena: int    # motor driver enable / speed (PWM)
    in1: int    # direction A
    in2: int    # direction B
    limit: int  # limit switch at the end of the extend stroke (wired to GND)


@dataclass(frozen=True)
class ActuatorConfig:
    pin_numbering: str         # "physical" (header position) or "bcm" (GPIO number)
    pins: ActuatorPins
    pwm_frequency: int
    speed: float               # 0.0-1.0
    max_extend_seconds: float  # give up if the limit switch isn't reached
    retract_seconds: float
    reverse_pause_seconds: float
    limit_poll_seconds: float

    def pin(self, number: int) -> PinId:
        """Translate a configured pin number into a gpiozero pin identifier."""
        return f"BOARD{number}" if self.pin_numbering == "physical" else number


@dataclass(frozen=True)
class Config:
    server: ServerConfig
    camera: CameraConfig
    ocr: OcrConfig
    actuator: ActuatorConfig


def load_config(path: Path = DEFAULT_CONFIG_PATH) -> Config:
    """Read and validate the JSON config file."""
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)

    try:
        camera = dict(raw["camera"])
        camera["resolution"] = tuple(camera["resolution"])
        actuator = dict(raw["actuator"])
        actuator["pins"] = ActuatorPins(**actuator["pins"])

        config = Config(
            server=ServerConfig(**raw["server"]),
            camera=CameraConfig(**camera),
            ocr=OcrConfig(**raw["ocr"]),
            actuator=ActuatorConfig(**actuator),
        )
    except (KeyError, TypeError) as error:
        raise ValueError(f"Invalid config file {path}: {error}") from None

    if config.actuator.pin_numbering not in ("physical", "bcm"):
        raise ValueError(
            f"Invalid config file {path}: actuator.pin_numbering must be "
            f"'physical' or 'bcm', got {config.actuator.pin_numbering!r}"
        )
    return config
