"""5x7 dot matrix ocr (HD44780 font), black on white

1. threshold to ink mask
2. dilate so dots join into blobs, keep text height blobs
3. deskew
4. split blobs into chars at lightest columns
5. sample 5x7 grid, match against font
6. group into lines, split words at wide gaps

code = first run of accepted chars matching code_pattern
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

import cv2
import numpy as np

from src.utils.config import ReaderConfig

# HD44780 rom patterns, top row first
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
    char: np.array([[bit == "1" for bit in row] for row in rows], dtype=np.float32)
    for char, rows in FONT.items()
}

# char height = 6 pitches + 1 dot (~0.8 pitch)
DOT_SIZE = 0.8
HEIGHT_IN_PITCHES = (ROWS - 1) + DOT_SIZE
# cell is 6 cols (5 + 1 blank), ink is ~(4 + dot) / 6 of the char pitch
CHAR_WIDTH_IN_PITCHES = ((COLS - 1) + DOT_SIZE) / (COLS + 1)
# full width char is ~(4 + dot) x (6 + dot)
CHAR_ASPECT = ((COLS - 1) + DOT_SIZE) / HEIGHT_IN_PITCHES

ACCEPTED_COLOR = (0, 200, 0)
REJECTED_COLOR = (0, 0, 255)


@dataclass(frozen=True)
class Glyph:
    """one char, frame px coords"""
    x: int
    y: int
    w: int
    h: int
    char: str
    match: float      # % of 35 dots agreeing with best char
    runner_up: str    # 2nd best char
    margin: float     # % points over runner_up
    accepted: bool    # match >= min_glyph_match and margin >= min_glyph_margin


@dataclass(frozen=True)
class Line:
    glyphs: list[Glyph]
    words: list[str]  # split on wide gaps, '?' = not accepted

    @property
    def text(self) -> str:
        return " ".join(self.words)


@dataclass(frozen=True)
class Reading:
    lines: list[Line]
    code: Optional[str]                    # first word matching code_pattern
    skew_degrees: float                    # rotation used to level text
    image: np.ndarray = field(repr=False)  # levelled ink mask, annotated, bgr


def read(frame: np.ndarray, cfg: ReaderConfig) -> Reading:
    """read chars from a bgr frame"""
    ink = find_ink(frame, cfg)
    skew = measure_skew(text_mask(ink, cfg), cfg.max_skew_degrees)
    ink = rotate(ink, skew)

    boxes = [box for blob in find_text_blobs(ink, cfg) for box in split_blob(ink, blob, cfg)]
    # use line median height for pitch, single chars get thrown off by bled/faded dots
    lines = []
    for row in group_rows(boxes):
        height = float(np.median([b[3] for b in row]))
        glyphs = [_read_glyph(ink, box, height, cfg) for box in row]
        lines.append(Line(glyphs=glyphs, words=_words(glyphs)))

    pattern = re.compile(cfg.code_pattern)
    # '?' can't be part of the code
    code = next((part for line in lines for word in line.words for part in word.split("?")
                 if pattern.fullmatch(part)), None)
    return Reading(lines=lines, code=code, skew_degrees=skew, image=_annotate_ink(ink, lines))


def find_ink(frame: np.ndarray, cfg: ReaderConfig) -> np.ndarray:
    """bool ink mask

    adaptive threshold so uneven lighting doesnt kill one side
    """
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (0, 0), 1)
    ink = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV,
                                cfg.threshold_block_px | 1, cfg.threshold_offset)
    return ink > 0


def find_text_blobs(ink: np.ndarray, cfg: ReaderConfig) -> list[tuple[int, int, int, int]]:
    """(x, y, w, h) of text height blobs, may be multiple chars"""
    size = 2 * cfg.dot_join_px + 1
    joined = cv2.dilate(ink.astype(np.uint8), np.ones((size, size), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(joined, connectivity=8)

    blobs = []
    for i in range(1, count):
        x, y, w, h, _ = (int(v) for v in stats[i])
        # shrink box back to the actual ink
        ys, xs = np.nonzero(ink[y:y + h, x:x + w] & (labels[y:y + h, x:x + w] == i))
        if ys.size == 0:
            continue
        x, y = x + int(xs.min()), y + int(ys.min())
        w, h = int(xs.max() - xs.min()) + 1, int(ys.max() - ys.min()) + 1
        # text height, at least "1" wide, not a long edge/shadow
        if cfg.min_char_height_px <= h <= cfg.max_char_height_px and 0.2 * h <= w <= 12 * h:
            blobs.append((x, y, w, h))
    return blobs


def text_mask(ink: np.ndarray, cfg: ReaderConfig) -> np.ndarray:
    """ink from text blobs only, no edges/shadows"""
    mask = np.zeros_like(ink)
    for x, y, w, h in find_text_blobs(ink, cfg):
        mask[y:y + h, x:x + w] = ink[y:y + h, x:x + w]
    return mask


def measure_skew(mask: np.ndarray, max_degrees: float, step: float = 0.5) -> float:
    """angle (deg) that makes row profile sharpest"""
    if not mask.any() or max_degrees <= 0:
        return 0.0
    small = cv2.resize(mask.astype(np.uint8) * 255, (mask.shape[1] // 2, mask.shape[0] // 2),
                       interpolation=cv2.INTER_AREA)
    best_angle, best_score = 0.0, -1.0
    for angle in np.arange(-max_degrees, max_degrees + step / 2, step):
        rows = rotate(small > 127, float(angle)).sum(axis=1).astype(np.float64)
        score = float(np.var(rows))
        if score > best_score:
            best_angle, best_score = float(angle), score
    return best_angle


def rotate(mask: np.ndarray, degrees: float) -> np.ndarray:
    """rotate bool mask about centre, + = ccw"""
    if degrees == 0:
        return mask
    h, w = mask.shape
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), degrees, 1.0)
    rotated = cv2.warpAffine(mask.astype(np.uint8), matrix, (w, h), flags=cv2.INTER_NEAREST)
    return rotated > 0


def split_blob(ink: np.ndarray, blob: tuple[int, int, int, int],
               cfg: ReaderConfig) -> list[tuple[int, int, int, int]]:
    """split blob into char boxes

    cut at blank columns first, anything still too wide gets grid cut
    """
    x, y, w, h = blob
    columns = ink[y:y + h, x:x + w].sum(axis=0)
    max_char_width = 1.2 * CHAR_ASPECT * h

    # rejoin pieces that fit in one char width (same char, gap between dot cols)
    pieces: list[list[int]] = []
    for left, right in _runs(columns > 0):
        if pieces and right - pieces[-1][0] <= max_char_width:
            pieces[-1][1] = right
        else:
            pieces.append([left, right])

    cells = []
    for left, right in pieces:
        if right - left > max_char_width:
            cells.extend(_grid_cut(columns, left, right, h, cfg))
        else:
            cells.append((left, right))

    boxes = []
    for left, right in cells:
        ys, xs = np.nonzero(ink[y:y + h, x + left:x + right])
        if ys.size:
            boxes.append((x + left + int(xs.min()), y + int(ys.min()),
                          int(xs.max() - xs.min()) + 1, int(ys.max() - ys.min()) + 1))
    return boxes


def _grid_cut(columns: np.ndarray, left: int, right: int, h: int,
              cfg: ReaderConfig) -> list[tuple[int, int]]:
    """even grid cut for touching chars, each cut snaps to nearby lightest column"""
    width = right - left
    expected_pitch = cfg.char_pitch_ratio * h
    count = max(1, round((width - CHAR_WIDTH_IN_PITCHES * expected_pitch) / expected_pitch) + 1)
    pitch = width / (count - 1 + CHAR_WIDTH_IN_PITCHES)
    cuts = [left]
    for i in range(1, count):
        gap_centre = left + i * pitch - (1 - CHAR_WIDTH_IN_PITCHES) * pitch / 2
        lo = max(cuts[-1] + 1, round(gap_centre - 0.15 * pitch))
        hi = min(right - 1, round(gap_centre + 0.15 * pitch) + 1)
        cuts.append(lo + int(np.argmin(columns[lo:hi])) if hi > lo else round(gap_centre))
    cuts.append(right)
    return list(zip(cuts, cuts[1:]))


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """(start, end) of each True run, end exclusive"""
    padded = np.concatenate(([False], mask, [False]))
    edges = np.flatnonzero(padded[1:] != padded[:-1])
    return [(int(edges[i]), int(edges[i + 1])) for i in range(0, len(edges), 2)]


def group_rows(boxes: list[tuple[int, int, int, int]]) -> list[list[tuple[int, int, int, int]]]:
    """group boxes into lines, top to bottom, left to right"""
    rows: list[list[tuple[int, int, int, int]]] = []
    for box in sorted(boxes, key=lambda b: b[1]):
        centre = box[1] + box[3] / 2
        for row in rows:
            first = row[0]
            if first[1] <= centre <= first[1] + first[3]:
                row.append(box)
                break
        else:
            rows.append([box])

    result = []
    for row in rows:
        # drop blobs that arent line height (label edge, holder etc)
        typical = float(np.median([b[3] for b in row]))
        row = sorted((b for b in row if 0.8 * typical <= b[3] <= 1.25 * typical),
                     key=lambda b: b[0])
        if row:
            result.append(row)
    return result


def _words(glyphs: list[Glyph]) -> list[str]:
    """split words at gaps > half char height"""
    words, word = [], ""
    for prev, glyph in zip([None] + glyphs, glyphs):
        if prev is not None and glyph.x - (prev.x + prev.w) > 0.5 * glyph.h:
            words.append(word)
            word = ""
        word += glyph.char if glyph.accepted else "?"
    words.append(word)
    return words


# grid placements to try: shifts in pitches + scales (dots not square, lens/tilt stretch)
_SHIFTS_X = np.linspace(-0.45, 0.45, 7)
_SHIFTS_Y = np.linspace(-0.3, 0.3, 3)
_SCALES_X = np.array([0.88, 0.94, 1.0, 1.06, 1.12])
_SCALES_Y = np.array([0.94, 1.0, 1.06])
_TEMPLATE_CHARS = list(TEMPLATES)
_TEMPLATE_STACK = np.stack([TEMPLATES[c] for c in _TEMPLATE_CHARS])  # (chars, 7, 5)
# half width of each dot sample window, in pitches
_DOT_WINDOW = 0.3


def _read_glyph(ink: np.ndarray, box: tuple[int, int, int, int], line_height: float,
                cfg: ReaderConfig) -> Glyph:
    """match one char against the font

    grid centred on the box at line pitch, nudged to best fit per char
    dots scored by ink coverage (partial credit), only own box ink counts
    """
    x, y, w, h = box
    pitch = line_height / HEIGHT_IN_PITCHES
    pad = int(np.ceil(pitch))
    own = np.pad(ink[y:y + h, x:x + w].astype(np.uint8), pad)
    integral = cv2.integral(own)
    cx, cy = pad + (w - 1) / 2, pad + (h - 1) / 2

    # dot centres per placement, (placements, 7, 5)
    sx, sy, dx, dy = (a.ravel()[:, None, None] for a in
                      np.meshgrid(_SCALES_X, _SCALES_Y, _SHIFTS_X, _SHIFTS_Y, indexing="ij"))
    cols = (np.arange(COLS) - (COLS - 1) / 2)[None, None, :]
    rows = (np.arange(ROWS) - (ROWS - 1) / 2)[None, :, None]
    xs = cx + (cols * sx + dx) * pitch
    ys = cy + (rows * sy + dy) * pitch
    xs, ys = np.broadcast_arrays(xs, ys)
    coverage = _window_mean(integral, xs, ys, max(1.0, _DOT_WINDOW * pitch))

    # agreement 0-35 for each placement x char
    inked = coverage.sum(axis=(1, 2))[:, None]
    lit = _TEMPLATE_STACK.sum(axis=(1, 2))[None, :]
    both = np.einsum("prc,trc->pt", coverage, _TEMPLATE_STACK)
    agreement = ROWS * COLS - inked - lit + 2 * both
    scores = agreement.max(axis=0) / (ROWS * COLS) * 100

    order = np.argsort(scores)[::-1]
    char, runner_up = _TEMPLATE_CHARS[order[0]], _TEMPLATE_CHARS[order[1]]
    match = round(float(scores[order[0]]), 1)
    margin = round(float(scores[order[0]] - scores[order[1]]), 1)
    # needs good match AND clear margin, otherwise '?' (e.g. C vs D)
    accepted = match >= cfg.min_glyph_match and margin >= cfg.min_glyph_margin
    return Glyph(x=x, y=y, w=w, h=h, char=char, match=match, runner_up=runner_up,
                 margin=margin, accepted=accepted)


def _window_mean(integral: np.ndarray, xs: np.ndarray, ys: np.ndarray,
                 half: float) -> np.ndarray:
    """ink fraction in square of half width `half` around each point"""
    height, width = integral.shape[0] - 1, integral.shape[1] - 1
    x0 = np.clip(np.round(xs - half).astype(int), 0, width)
    x1 = np.clip(np.round(xs + half).astype(int) + 1, 0, width)
    y0 = np.clip(np.round(ys - half).astype(int), 0, height)
    y1 = np.clip(np.round(ys + half).astype(int) + 1, 0, height)
    total = (integral[y1, x1] - integral[y0, x1] - integral[y1, x0] + integral[y0, x0])
    area = np.maximum((x1 - x0) * (y1 - y0), 1)
    return total / area


def _annotate_ink(ink: np.ndarray, lines: list[Line]) -> np.ndarray:
    image = cv2.cvtColor(np.where(ink, 0, 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)
    for line in lines:
        for g in line.glyphs:
            color = ACCEPTED_COLOR if g.accepted else REJECTED_COLOR
            cv2.rectangle(image, (g.x - 1, g.y - 1), (g.x + g.w, g.y + g.h), color, 1)
    return image


def annotate(frame: np.ndarray, reading: Reading) -> np.ndarray:
    """levelled frame with char boxes and code/text label"""
    h, w = frame.shape[:2]
    annotated = frame.copy()
    if reading.skew_degrees:
        matrix = cv2.getRotationMatrix2D((w / 2, h / 2), reading.skew_degrees, 1.0)
        annotated = cv2.warpAffine(frame, matrix, (w, h), flags=cv2.INTER_LINEAR)
    for line in reading.lines:
        for g in line.glyphs:
            color = ACCEPTED_COLOR if g.accepted else REJECTED_COLOR
            cv2.rectangle(annotated, (g.x - 1, g.y - 1), (g.x + g.w, g.y + g.h), color, 1)
    label = reading.code or " / ".join(line.text for line in reading.lines) or "no characters"
    cv2.putText(annotated, label, (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7,
                ACCEPTED_COLOR if reading.code else REJECTED_COLOR, 2)
    return annotated


def encode_png(image: np.ndarray) -> bytes:
    """png encode"""
    ok, png = cv2.imencode(".png", image)
    if not ok:
        raise ValueError("Could not encode image as PNG.")
    return png.tobytes()
