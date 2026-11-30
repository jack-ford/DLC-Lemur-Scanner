"""Digit recognition: preprocess a camera frame and read it with Tesseract."""

from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple

import cv2
import numpy as np
import pytesseract

from utils.config import OcrConfig

BOX_COLOR = (0, 255, 0)


class TextBox(NamedTuple):
    """A recognized word, in original-frame pixel coordinates."""
    x: int
    y: int
    w: int
    h: int
    text: str


@dataclass(frozen=True)
class OcrResult:
    boxes: list[TextBox]
    binary: np.ndarray  # the preprocessed image Tesseract read

    @property
    def text(self) -> str:
        return " ".join(box.text for box in self.boxes)


def read(frame: np.ndarray, cfg: OcrConfig) -> OcrResult:
    """Read the digits in a camera frame."""
    binary = preprocess(frame, cfg)
    return OcrResult(boxes=find_text(binary, cfg), binary=binary)


def preprocess(frame: np.ndarray, cfg: OcrConfig) -> np.ndarray:
    """Turn a color frame into a clean black-and-white image for OCR.

    Uses the red channel (dark ink vs. bright orange/pink background) and an
    adaptive threshold so uneven lighting doesn't split the image into
    bright and dark halves the way a single global threshold does.
    """
    red = frame[:, :, 2]
    red = cv2.resize(red, None, fx=cfg.scale, fy=cfg.scale, interpolation=cv2.INTER_CUBIC)
    red = cv2.GaussianBlur(red, (3, 3), 0)
    binary = cv2.adaptiveThreshold(red, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                   cv2.THRESH_BINARY, cfg.threshold_block_size, cfg.threshold_c)
    binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    return cv2.copyMakeBorder(binary, cfg.pad, cfg.pad, cfg.pad, cfg.pad,
                              cv2.BORDER_CONSTANT, value=255)


def find_text(binary: np.ndarray, cfg: OcrConfig) -> list[TextBox]:
    """Return the confidently recognized words in a preprocessed image."""
    data = pytesseract.image_to_data(
        binary, config=cfg.tesseract_config, output_type=pytesseract.Output.DICT
    )
    boxes = []
    for i, word in enumerate(data["text"]):
        word = word.strip()
        if word and float(data["conf"][i]) >= cfg.min_confidence:
            # undo the padding and upscaling applied in preprocess()
            boxes.append(TextBox(
                x=(data["left"][i] - cfg.pad) // cfg.scale,
                y=(data["top"][i] - cfg.pad) // cfg.scale,
                w=data["width"][i] // cfg.scale,
                h=data["height"][i] // cfg.scale,
                text=word,
            ))
    return boxes


def draw_boxes(frame: np.ndarray, boxes: list[TextBox]) -> np.ndarray:
    """Return a copy of `frame` with each box and its text drawn on it."""
    annotated = frame.copy()
    for box in boxes:
        cv2.rectangle(annotated, (box.x, box.y), (box.x + box.w, box.y + box.h), BOX_COLOR, 2)
        cv2.putText(annotated, box.text, (box.x, max(box.y - 5, 12)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, BOX_COLOR, 1)
    return annotated
