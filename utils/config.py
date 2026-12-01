"""Typed access to the settings in config.json."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Union

from .paths import CONFIG_PATH, ROOT_DIR

PinId = Union[int, str]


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
class ReaderConfig:
    """How the code is read off the label (see core/ocr.py)."""
    threshold_block_px: int    # neighbourhood (px) each pixel is compared against
    threshold_offset: int      # how much darker than its neighbourhood ink must be
    dot_join_px: int           # grow ink by this much so a character's dots join up
    min_char_height_px: int    # ignore blobs shorter than this (specks)
    max_char_height_px: int    # ignore blobs taller than this (edges, shadows)
    char_pitch_ratio: float    # distance between characters, as a fraction of their height
    max_skew_degrees: float    # straighten text tilted by up to this much
    min_glyph_match: float     # % of a character's 35 dots that must match the font
    min_glyph_margin: float    # % points it must beat the next-best character by (1 dot = 2.9)
    code_pattern: str          # regex a whole word must match to count as the code
    preview_interval_seconds: float  # how often the reader hardware test re-reads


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
    read_attempts: int         # most frames to read before giving up
    required_matches: int      # identical reads needed before a code is accepted


@dataclass(frozen=True)
class HistoryConfig:
    file: Path                 # relative paths are relative to the repo root
    max_entries: int


@dataclass(frozen=True)
class NamesConfig:
    file: Path                 # relative paths are relative to the repo root


@dataclass(frozen=True)
class Config:
    server: ServerConfig
    camera: CameraConfig
    reader: ReaderConfig
    actuator: ActuatorConfig
    scan: ScanConfig
    history: HistoryConfig
    names: NamesConfig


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
        names = dict(raw["names"])
        names["file"] = ROOT_DIR / names["file"]

        config = Config(
            server=ServerConfig(**raw["server"]),
            camera=CameraConfig(**camera),
            reader=ReaderConfig(**raw["reader"]),
            actuator=ActuatorConfig(**actuator),
            scan=ScanConfig(**raw["scan"]),
            history=HistoryConfig(**history),
            names=NamesConfig(**names),
        )
    except (KeyError, TypeError) as error:
        raise ValueError(f"Invalid config file {path}: {error}") from None

    if config.actuator.pin_numbering not in ("physical", "bcm"):
        raise ValueError(
            f"Invalid config file {path}: actuator.pin_numbering must be "
            f"'physical' or 'bcm', got {config.actuator.pin_numbering!r}"
        )
    try:
        re.compile(config.reader.code_pattern)
    except re.error as error:
        raise ValueError(f"Invalid config file {path}: reader.code_pattern: {error}") from None
    if not 1 <= config.scan.required_matches <= config.scan.read_attempts:
        raise ValueError(
            f"Invalid config file {path}: scan.required_matches must be between 1 "
            f"and scan.read_attempts"
        )
    return config
