"""Read the code: black 5x7 dot-matrix characters (HD44780-style font) on white.

1. Threshold the frame into ink and paper.
2. Grow the ink slightly so each character's dots join into one blob. Blobs of
   text height are text; neighbouring characters may have merged into one.
3. Measure the text's tilt and rotate it level.
4. Cut each blob into characters, at the lightest column near each expected
   character boundary.
5. Sample each character's 5x7 dot grid and match it against the font.
6. Group characters into lines, and lines into words at wide gaps.

A run of confidently matched characters that fits `code_pattern` is the code.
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
    char: np.array([[bit == "1" for bit in row] for row in rows], dtype=np.float32)
    for char, rows in FONT.items()
}

# A character is 7 dot rows tall: 6 dot pitches plus one dot (~0.8 of a pitch).
DOT_SIZE = 0.8
HEIGHT_IN_PITCHES = (ROWS - 1) + DOT_SIZE
# A character cell is 6 dot columns (5 + 1 blank), so a character's ink is
# about (4 + dot) / 6 of the distance from one character to the next.
CHAR_WIDTH_IN_PITCHES = ((COLS - 1) + DOT_SIZE) / (COLS + 1)
# A full-width character's ink is about (4 + dot) wide by (6 + dot) tall.
CHAR_ASPECT = ((COLS - 1) + DOT_SIZE) / HEIGHT_IN_PITCHES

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
    match: float      # % of the 35 dots that agree with the best font character
    runner_up: str    # the next-best character
    margin: float     # how many % points `char` beat `runner_up` by
    accepted: bool    # match >= min_glyph_match and margin >= min_glyph_margin


@dataclass(frozen=True)
class Line:
    glyphs: list[Glyph]
    words: list[str]  # runs of characters separated by wide gaps; '?' = no confident match

    @property
    def text(self) -> str:
        return " ".join(self.words)


@dataclass(frozen=True)
class Reading:
    lines: list[Line]
    code: Optional[str]                    # the first word matching code_pattern
    skew_degrees: float                    # how far the text was rotated to level it
    image: np.ndarray = field(repr=False)  # the levelled ink mask that was read, annotated (BGR)


def read(frame: np.ndarray, cfg: ReaderConfig) -> Reading:
    """Read the characters in a BGR camera frame."""
    ink = find_ink(frame, cfg)
    skew = measure_skew(text_mask(ink, cfg), cfg.max_skew_degrees)
    ink = rotate(ink, skew)

    boxes = [box for blob in find_text_blobs(ink, cfg) for box in split_blob(ink, blob, cfg)]
    # Every character in a line has the same dot pitch, so take it from the
    # line's typical height rather than each character's own (which a bled or
    # faded dot can stretch or shrink).
    lines = []
    for row in group_rows(boxes):
        height = float(np.median([b[3] for b in row]))
        glyphs = [_read_glyph(ink, box, height, cfg) for box in row]
        lines.append(Line(glyphs=glyphs, words=_words(glyphs)))

    pattern = re.compile(cfg.code_pattern)
    # An unmatched character ('?') can never be part of the code.
    code = next((part for line in lines for word in line.words for part in word.split("?")
                 if pattern.fullmatch(part)), None)
    return Reading(lines=lines, code=code, skew_degrees=skew, image=_annotate_ink(ink, lines))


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


def find_text_blobs(ink: np.ndarray, cfg: ReaderConfig) -> list[tuple[int, int, int, int]]:
    """Bounding boxes (x, y, w, h) of text-height blobs, each one or more characters."""
    size = 2 * cfg.dot_join_px + 1
    joined = cv2.dilate(ink.astype(np.uint8), np.ones((size, size), np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(joined, connectivity=8)

    blobs = []
    for i in range(1, count):
        x, y, w, h, _ = (int(v) for v in stats[i])
        # Undo the growth: tighten the box to the ink inside this blob.
        ys, xs = np.nonzero(ink[y:y + h, x:x + w] & (labels[y:y + h, x:x + w] == i))
        if ys.size == 0:
            continue
        x, y = x + int(xs.min()), y + int(ys.min())
        w, h = int(xs.max() - xs.min()) + 1, int(ys.max() - ys.min()) + 1
        # Text height, at least as wide as a "1", and not a long thin edge or shadow.
        if cfg.min_char_height_px <= h <= cfg.max_char_height_px and 0.2 * h <= w <= 12 * h:
            blobs.append((x, y, w, h))
    return blobs


def text_mask(ink: np.ndarray, cfg: ReaderConfig) -> np.ndarray:
    """The ink that belongs to text-height blobs, ignoring label edges and shadows."""
    mask = np.zeros_like(ink)
    for x, y, w, h in find_text_blobs(ink, cfg):
        mask[y:y + h, x:x + w] = ink[y:y + h, x:x + w]
    return mask


def measure_skew(mask: np.ndarray, max_degrees: float, step: float = 0.5) -> float:
    """The rotation (degrees) that makes text rows sharpest, i.e. levels the text."""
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
    """Rotate a boolean mask about its centre (positive = counter-clockwise)."""
    if degrees == 0:
        return mask
    h, w = mask.shape
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), degrees, 1.0)
    rotated = cv2.warpAffine(mask.astype(np.uint8), matrix, (w, h), flags=cv2.INTER_NEAREST)
    return rotated > 0


def split_blob(ink: np.ndarray, blob: tuple[int, int, int, int],
               cfg: ReaderConfig) -> list[tuple[int, int, int, int]]:
    """Cut a blob into its characters; each box is tightened to that character's ink.

    Characters are separated by blank columns in the ink, even when growing the
    ink has joined them into one blob, so cut there first. Pieces that are
    still too wide for one character really do touch, so cut those on a grid.
    """
    x, y, w, h = blob
    columns = ink[y:y + h, x:x + w].sum(axis=0)
    max_char_width = 1.2 * CHAR_ASPECT * h

    # Pieces between blank columns. Rejoin neighbours that together are no wider
    # than one character: those are dot columns of the same character.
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
    """Cut touching characters on an even grid (the font is monospaced), letting
    each cut move a little to the lightest column between cells."""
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
    """(start, end) index pairs of each run of True values, end exclusive."""
    padded = np.concatenate(([False], mask, [False]))
    edges = np.flatnonzero(padded[1:] != padded[:-1])
    return [(int(edges[i]), int(edges[i + 1])) for i in range(0, len(edges), 2)]


def group_rows(boxes: list[tuple[int, int, int, int]]) -> list[list[tuple[int, int, int, int]]]:
    """Group character boxes (x, y, w, h) into lines, top to bottom, each left to right."""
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
        # Characters in a line are all the same height; drop blobs that aren't
        # (bits of the label edge or holder that happen to sit on the same line).
        typical = float(np.median([b[3] for b in row]))
        row = sorted((b for b in row if 0.8 * typical <= b[3] <= 1.25 * typical),
                     key=lambda b: b[0])
        if row:
            result.append(row)
    return result


def _words(glyphs: list[Glyph]) -> list[str]:
    """Split a line's characters into words at gaps wider than about half a character height."""
    words, word = [], ""
    for prev, glyph in zip([None] + glyphs, glyphs):
        if prev is not None and glyph.x - (prev.x + prev.w) > 0.5 * glyph.h:
            words.append(word)
            word = ""
        word += glyph.char if glyph.accepted else "?"
    words.append(word)
    return words


# Where to try the dot grid, relative to where the character's box puts it:
# shifts in dot pitches, and horizontal pitch scales (dots aren't quite square,
# and the lens or a tilted label can stretch them).
_SHIFTS_X = np.linspace(-0.45, 0.45, 7)
_SHIFTS_Y = np.linspace(-0.3, 0.3, 3)
_SCALES_X = np.array([0.88, 0.94, 1.0, 1.06, 1.12])
_SCALES_Y = np.array([0.94, 1.0, 1.06])
_TEMPLATE_CHARS = list(TEMPLATES)
_TEMPLATE_STACK = np.stack([TEMPLATES[c] for c in _TEMPLATE_CHARS])  # (chars, 7, 5)
# Half the width of the window each dot is judged over, in dot pitches.
_DOT_WINDOW = 0.3


def _read_glyph(ink: np.ndarray, box: tuple[int, int, int, int], line_height: float,
                cfg: ReaderConfig) -> Glyph:
    """Match one character against the font.

    The dot grid is laid out at the line's dot pitch and centred on the
    character (every character in the font is centred in its 5 columns, even a
    narrow "1"), then nudged around to wherever it fits each font character best.
    Each dot is scored by how much of it is inked, not just lit/unlit, so a
    faint or bled dot only costs part of a point. Only the ink inside the
    character's own box counts, so a grid nudged sideways can't borrow dots
    from the next character.
    """
    x, y, w, h = box
    pitch = line_height / HEIGHT_IN_PITCHES
    pad = int(np.ceil(pitch))
    own = np.pad(ink[y:y + h, x:x + w].astype(np.uint8), pad)
    integral = cv2.integral(own)
    cx, cy = pad + (w - 1) / 2, pad + (h - 1) / 2

    # Dot centres for every placement: (placements, 7, 5) arrays of x and y.
    sx, sy, dx, dy = (a.ravel()[:, None, None] for a in
                      np.meshgrid(_SCALES_X, _SCALES_Y, _SHIFTS_X, _SHIFTS_Y, indexing="ij"))
    cols = (np.arange(COLS) - (COLS - 1) / 2)[None, None, :]
    rows = (np.arange(ROWS) - (ROWS - 1) / 2)[None, :, None]
    xs = cx + (cols * sx + dx) * pitch
    ys = cy + (rows * sy + dy) * pitch
    xs, ys = np.broadcast_arrays(xs, ys)
    coverage = _window_mean(integral, xs, ys, max(1.0, _DOT_WINDOW * pitch))

    # Agreement (0-35 dots) of every placement with every font character.
    inked = coverage.sum(axis=(1, 2))[:, None]
    lit = _TEMPLATE_STACK.sum(axis=(1, 2))[None, :]
    both = np.einsum("prc,trc->pt", coverage, _TEMPLATE_STACK)
    agreement = ROWS * COLS - inked - lit + 2 * both
    scores = agreement.max(axis=0) / (ROWS * COLS) * 100

    order = np.argsort(scores)[::-1]
    char, runner_up = _TEMPLATE_CHARS[order[0]], _TEMPLATE_CHARS[order[1]]
    match = round(float(scores[order[0]]), 1)
    margin = round(float(scores[order[0]] - scores[order[1]]), 1)
    # Count it only if it matches well AND clearly beats the next-best character,
    # so an ambiguous character (say, C vs D) is reported as '?' rather than guessed.
    accepted = match >= cfg.min_glyph_match and margin >= cfg.min_glyph_margin
    return Glyph(x=x, y=y, w=w, h=h, char=char, match=match, runner_up=runner_up,
                 margin=margin, accepted=accepted)


def _window_mean(integral: np.ndarray, xs: np.ndarray, ys: np.ndarray,
                 half: float) -> np.ndarray:
    """Fraction of inked pixels in the square of half-width `half` around each (x, y)."""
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
    """The camera frame levelled like the reading, with each character boxed and
    the code (or what was read) written on."""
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
    """Losslessly encode an image, e.g. to show what the reader analysed."""
    ok, png = cv2.imencode(".png", image)
    if not ok:
        raise ValueError("Could not encode image as PNG.")
    return png.tobytes()
