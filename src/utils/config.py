"""config.json loader"""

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
    autofocus_mode: int        # 2 = continuous (cam module 3 only)
    jpeg_quality: int          # 0-100
    stream_max_fps: float      # live feed fps cap


@dataclass(frozen=True)
class ReaderConfig:
    """ocr settings, see core/ocr.py"""
    threshold_block_px: int    # adaptive threshold window px
    threshold_offset: int      # how much darker than surroundings ink must be
    dot_join_px: int           # dilate amount to join dots
    min_char_height_px: int    # smaller = specks
    max_char_height_px: int    # bigger = edges/shadows
    char_pitch_ratio: float    # char spacing / char height
    max_skew_degrees: float    # max deskew
    min_glyph_match: float     # % of 35 dots that must match
    min_glyph_margin: float    # % points over runner up (1 dot = 2.9)
    code_pattern: str          # regex for a valid code
    preview_interval_seconds: float  # test_ocr re-read interval


@dataclass(frozen=True)
class ActuatorPins:
    ena: int    # enable / speed (pwm)
    in1: int    # dir A
    in2: int    # dir B
    limit: int  # limit switch, wired to GND


@dataclass(frozen=True)
class ActuatorConfig:
    pin_numbering: str         # "physical" or "bcm"
    pins: ActuatorPins
    pwm_frequency: int
    speed: float               # 0.0-1.0
    max_extend_seconds: float  # timeout for hitting limit
    retract_seconds: float
    reverse_pause_seconds: float
    limit_poll_seconds: float

    def pin(self, number: int) -> PinId:
        """config pin -> gpiozero pin id"""
        return f"BOARD{number}" if self.pin_numbering == "physical" else number


@dataclass(frozen=True)
class ScanConfig:
    read_attempts: int         # max frames per scan
    required_matches: int      # matching reads needed to accept


@dataclass(frozen=True)
class HistoryConfig:
    file: Path                 # relative to repo root
    max_entries: int


@dataclass(frozen=True)
class NamesConfig:
    file: Path                 # relative to repo root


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
    """load + validate config"""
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
