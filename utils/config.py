"""Typed access to the settings in config.json."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Union

from .paths import CONFIG_PATH, ROOT_DIR

PinId = Union[int, str]

OCR_THRESHOLDS = ("none", "adaptive")


@dataclass(frozen=True)
class ServerConfig:
    port: int


@dataclass(frozen=True)
class CameraConfig:
    resolution: tuple[int, int]
    hflip: bool
    vflip: bool
    autofocus_mode: int        # 2 = continuous (Camera Module 3 only)
    jpeg_quality: int          # live feed quality, 0-100
    stream_max_fps: float      # cap on live feed frame rate, to spare the CPU


@dataclass(frozen=True)
class OcrConfig:
    interval_seconds: float    # how often the OCR hardware test re-reads
    min_confidence: float      # ignore words Tesseract is less sure about (0-100)
    scale: int                 # upscale factor so digits are ~30-40 px tall
    pad: int                   # white border so text never touches the edge
    threshold: str             # "none" (Tesseract binarizes) or "adaptive"
    threshold_block_size: int  # adaptive only: neighbourhood size (odd, px)
    threshold_c: int           # adaptive only: offset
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
class ScanConfig:
    ocr_attempts: int          # frames to try before reporting "no code"


@dataclass(frozen=True)
class HistoryConfig:
    file: Path                 # relative paths are relative to the repo root
    max_entries: int


@dataclass(frozen=True)
class Config:
    server: ServerConfig
    camera: CameraConfig
    ocr: OcrConfig
    actuator: ActuatorConfig
    scan: ScanConfig
    history: HistoryConfig


def load_config(path: Path = CONFIG_PATH) -> Config:
    """Read and validate the JSON config file."""
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)

    try:
        camera = dict(raw["camera"])
        camera["resolution"] = tuple(camera["resolution"])
        actuator = dict(raw["actuator"])
        actuator["pins"] = ActuatorPins(**actuator["pins"])
        history = dict(raw["history"])
        history["file"] = ROOT_DIR / history["file"]

        config = Config(
            server=ServerConfig(**raw["server"]),
            camera=CameraConfig(**camera),
            ocr=OcrConfig(**raw["ocr"]),
            actuator=ActuatorConfig(**actuator),
            scan=ScanConfig(**raw["scan"]),
            history=HistoryConfig(**history),
        )
    except (KeyError, TypeError) as error:
        raise ValueError(f"Invalid config file {path}: {error}") from None

    if config.actuator.pin_numbering not in ("physical", "bcm"):
        raise ValueError(
            f"Invalid config file {path}: actuator.pin_numbering must be "
            f"'physical' or 'bcm', got {config.actuator.pin_numbering!r}"
        )
    if config.ocr.threshold not in OCR_THRESHOLDS:
        raise ValueError(
            f"Invalid config file {path}: ocr.threshold must be one of "
            f"{', '.join(OCR_THRESHOLDS)}, got {config.ocr.threshold!r}"
        )
    if config.scan.ocr_attempts < 1:
        raise ValueError(f"Invalid config file {path}: scan.ocr_attempts must be at least 1")
    return config
