"""Read the code: black 5x7 dot-matrix characters (HD44780-style font) on white.

1. Threshold the frame into ink and paper.
2. Grow the ink slightly so each character's separate dots join into one blob.
3. Each blob of the right size is a character. Group them into lines.
4. Sample each character's 5x7 dot grid and match it against the font.

A line whose characters all match confidently and fits `code_pattern` is the code.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

import cv2
import numpy as np

from utils.config import ReaderConfig

# HD44780 ROM patterns for the characters a code can contain, top row first.
FONT = {
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00010", "00100", "01000", "11111"),
    "3": ("11111", "00010", "00100", "00010", "00001", "10001", "01110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "11110", "00001", "00001", "10001", "01110"),
    "6": ("00110", "01000", "10000", "11110", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00010", "01100"),
    "A": ("01110", "10001", "10001", "10001", "11111", "10001", "10001"),
    "B": ("11110", "10001", "10001", "11110", "10001", "10001", "11110"),
    "C": ("01110", "10001", "10000", "10000", "10000", "10001", "01110"),
    "D": ("11100", "10010", "10001", "10001", "10001", "10010", "11100"),
    "E": ("11111", "10000", "10000", "11110", "10000", "10000", "11111"),
    "F": ("11111", "10000", "10000", "11110", "10000", "10000", "10000"),
}
ROWS, COLS = 7, 5
TEMPLATES = {
    char: np.array([[bit == "1" for bit in row] for row in rows]) for char, rows in FONT.items()
}

# A character is 7 dot rows tall: 6 dot pitches plus one dot (~0.8 of a pitch).
DOT_SIZE = 0.8
HEIGHT_IN_PITCHES = (ROWS - 1) + DOT_SIZE

ACCEPTED_COLOR = (0, 200, 0)
REJECTED_COLOR = (0, 0, 255)


@dataclass(frozen=True)
class Glyph:
    """One character, in frame pixel coordinates."""
    x: int
    y: int
    w: int
    h: int
    char: str
    match: float    # % of the 35 dots that agree with the best font character
    accepted: bool  # match >= min_glyph_match


@dataclass(frozen=True)
class Line:
    glyphs: list[Glyph]

    @property
    def text(self) -> str:
        """The line's characters, with '?' for any that didn't match confidently."""
        return "".join(g.char if g.accepted else "?" for g in self.glyphs)


@dataclass(frozen=True)
class Reading:
    lines: list[Line]
    code: Optional[str]                    # the first line matching code_pattern
    image: np.ndarray = field(repr=False)  # the ink mask that was read, annotated (BGR)


def read(frame: np.ndarray, cfg: ReaderConfig) -> Reading:
    """Read the characters in a BGR camera frame."""
    ink = find_ink(frame, cfg)
    glyphs = [g for g in (_read_glyph(ink, box, cfg) for box in find_characters(ink, cfg))
              if g is not None]
    lines = group_lines(glyphs)
    pattern = re.compile(cfg.code_pattern)
    code = next((line.text for line in lines if pattern.fullmatch(line.text)), None)
    return Reading(lines=lines, code=code, image=_annotate_ink(ink, lines))


def find_ink(frame: np.ndarray, cfg: ReaderConfig) -> np.ndarray:
    """Boolean mask of dark ink on light paper.

    Each pixel is compared with the average of its neighbourhood rather than one
    global cutoff, so a lighting gradient across the label doesn't black out a side.
    """
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (0, 0), 1)
    ink = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV,
                                cfg.threshold_block_px | 1, cfg.threshold_offset)
    return ink > 0


def find_characters(ink: np.ndarray, cfg: ReaderConfig) -> list[tuple[int, int, int, int]]:
    """Bounding boxes (x, y, w, h) of blobs shaped like one character."""
    size = 2 * cfg.dot_join_px + 1
    joined = cv2.dilate(ink.astype(np.uint8), np.ones((size, size), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(joined, connectivity=8)

    boxes = []
    for i in range(1, count):
        x, y, w, h, _ = (int(v) for v in stats[i])
        # Undo the growth: tighten the box to the ink inside this blob.
        ys, xs = np.nonzero(ink[y:y + h, x:x + w] & (labels[y:y + h, x:x + w] == i))
        if ys.size == 0:
            continue
        x, y = x + int(xs.min()), y + int(ys.min())
        w, h = int(xs.max() - xs.min()) + 1, int(ys.max() - ys.min()) + 1
        # A character is taller than wide: 5 columns (or 3 for "1") by 7 rows.
        if cfg.min_char_height_px <= h <= cfg.max_char_height_px and 0.2 * h <= w <= 1.0 * h:
            boxes.append((x, y, w, h))
    return boxes


def group_lines(glyphs: list[Glyph]) -> list[Line]:
    """Group characters into lines (top to bottom), each sorted left to right."""
    lines: list[list[Glyph]] = []
    for glyph in sorted(glyphs, key=lambda g: g.y):
        centre = glyph.y + glyph.h / 2
        for line in lines:
            first = line[0]
            if first.y <= centre <= first.y + first.h:
                line.append(glyph)
                break
        else:
            lines.append([glyph])
    return [Line(sorted(line, key=lambda g: g.x)) for line in lines]


def _read_glyph(ink: np.ndarray, box: tuple[int, int, int, int],
                cfg: ReaderConfig) -> Optional[Glyph]:
    x, y, w, h = box
    pitch = h / HEIGHT_IN_PITCHES
    dot = DOT_SIZE * pitch
    ncols = int(np.clip(round((w - dot) / pitch) + 1, 1, COLS))
    col_step = (w - dot) / (ncols - 1) if ncols > 1 else 0.0
    row_step = (h - dot) / (ROWS - 1)
    radius = max(1, round(0.25 * pitch))
    offset = (COLS - ncols) // 2  # narrow characters (like "1") sit centred

    sampled = np.zeros((ROWS, COLS), dtype=bool)
    for r in range(ROWS):
        cy = round(y + dot / 2 + r * row_step)
        for c in range(ncols):
            cx = round(x + dot / 2 + c * col_step)
            window = ink[max(0, cy - radius):cy + radius + 1, max(0, cx - radius):cx + radius + 1]
            sampled[r, c + offset] = window.mean() > 0.5

    scores = {char: float((template == sampled).mean()) * 100
              for char, template in TEMPLATES.items()}
    char = max(scores, key=scores.get)
    match = round(scores[char], 1)
    return Glyph(x=x, y=y, w=w, h=h, char=char, match=match,
                 accepted=match >= cfg.min_glyph_match)


def _annotate_ink(ink: np.ndarray, lines: list[Line]) -> np.ndarray:
    image = cv2.cvtColor(np.where(ink, 0, 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)
    for line in lines:
        for g in line.glyphs:
            color = ACCEPTED_COLOR if g.accepted else REJECTED_COLOR
            cv2.rectangle(image, (g.x - 1, g.y - 1), (g.x + g.w, g.y + g.h), color, 1)
    return image


def annotate(frame: np.ndarray, reading: Reading) -> np.ndarray:
    """A copy of a camera frame with each character boxed and the code written on."""
    annotated = frame.copy()
    for line in reading.lines:
        for g in line.glyphs:
            color = ACCEPTED_COLOR if g.accepted else REJECTED_COLOR
            cv2.rectangle(annotated, (g.x - 1, g.y - 1), (g.x + g.w, g.y + g.h), color, 1)
    label = reading.code or " / ".join(line.text for line in reading.lines) or "no characters"
    cv2.putText(annotated, label, (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7,
                ACCEPTED_COLOR if reading.code else REJECTED_COLOR, 2)
    return annotated


def encode_png(image: np.ndarray) -> bytes:
    """Losslessly encode an image, e.g. to show what the reader analysed."""
    ok, png = cv2.imencode(".png", image)
    if not ok:
        raise ValueError("Could not encode image as PNG.")
    return png.tobytes()
