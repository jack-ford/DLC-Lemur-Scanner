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
    image: np.ndarray  # the preprocessed image Tesseract read

    @property
    def text(self) -> str:
        return " ".join(box.text for box in self.boxes)


def read(frame: np.ndarray, cfg: OcrConfig) -> OcrResult:
    """Read the digits in a camera frame."""
    image = preprocess(frame, cfg)
    return OcrResult(boxes=find_text(image, cfg), image=image)


def preprocess(frame: np.ndarray, cfg: OcrConfig) -> np.ndarray:
    """Prepare a color frame for OCR.

    Keeps the red channel (dark ink vs. bright orange/pink background), then
    upscales and lightly blurs it. With `threshold` "none" the grayscale image
    goes to Tesseract as-is and Tesseract binarizes it itself. With "adaptive"
    it's turned black-and-white here, judging each pixel against its own
    neighbourhood so uneven lighting doesn't black out half the image.
    """
    image = frame[:, :, 2]
    image = cv2.resize(image, None, fx=cfg.scale, fy=cfg.scale, interpolation=cv2.INTER_CUBIC)
    image = cv2.GaussianBlur(image, (3, 3), 0)
    if cfg.threshold == "adaptive":
        image = cv2.adaptiveThreshold(image, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                      cv2.THRESH_BINARY, cfg.threshold_block_size,
                                      cfg.threshold_c)
        image = cv2.morphologyEx(image, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    return cv2.copyMakeBorder(image, cfg.pad, cfg.pad, cfg.pad, cfg.pad,
                              cv2.BORDER_CONSTANT, value=255)


def find_text(image: np.ndarray, cfg: OcrConfig) -> list[TextBox]:
    """Return the confidently recognized words in a preprocessed image."""
    data = pytesseract.image_to_data(
        image, config=cfg.tesseract_config, output_type=pytesseract.Output.DICT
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
