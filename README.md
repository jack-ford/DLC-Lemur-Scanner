# EGR101 rig

A Raspberry Pi scanner. Tap **Scan** on your phone: a linear actuator extends
until it hits a limit switch, then retracts, and the camera reads the code with
OCR. Every detected code is saved to a history.

## Layout

| Path | What it is |
| --- | --- |
| `main.py` | The app: scan controller plus the web control panel |
| `core/camera.py` | Camera capture and the live JPEG feed |
| `core/ocr.py` | Reads the code: finds the dot-matrix characters and matches them to the font |
| `core/actuator.py` | Actuator motor driver and limit-switch cycle |
| `core/history.py` | Saved list of detected codes |
| `core/names.py` | Saved names for IDs |
| `utils/config.py` | Loads and validates `config.json` |
| `utils/web.py` | Small HTTP server: pages, static files, JSON API, MJPEG streams |
| `testing/` | Hardware tests, one per part (see below) |
| `static/` | Web pages, styles and scripts |
| `config.json` | Every pin, timing and tuning value |
| `data/history.json` | Detection history, created on first scan (not in git) |
| `data/names.json` | Names given to IDs, created when the first name is added (not in git) |

## Running

On the Pi, from the repo root with the venv active:

```sh
python main.py
```

Then open `http://<pi-hostname>.local:8000` on your phone.

- **Scan** (middle): the latest code and a button to run a scan.
- **Camera**: swipe right, or tap the tab, for the live feed. It only streams
  while it's on screen.
- **History**: swipe left, or tap the tab, for past detections, newest first.

### Names

Tick **Names** (under Debug, top left of the Scan screen) to show names. It's on by
default and remembered per phone. With it on:
- A named ID shows its name in large text, with the ID underneath, on the Scan screen
  and in the History.
- **Add name** (or **Edit name** once it has one) is at the top right of the Scan
  screen, and beside each entry in the History. Editing a name also offers
  **Delete name**.

Names are kept per ID in `data/names.json`, so they survive restarts and clearing
the history.

## Hardware tests

Each part can be tested on its own:

```sh
python -m testing.test_camera     # live feed only
python -m testing.test_ocr        # live feed with characters boxed, and what the reader sees
python -m testing.test_actuator   # press Enter for one actuator cycle
```

The test scripts must be run with `-m` from the repo root. Stop `main.py` first,
because only one program can use the camera and GPIO pins at a time.

## Pi setup

```sh
sudo apt install -y --no-install-recommends git python3-venv python3-picamera2 \
    python3-opencv python3-numpy python3-gpiozero python3-lgpio
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
```

No pip packages are needed. Tesseract isn't used any more, so a Pi that already
has `tesseract-ocr` and `pytesseract` can keep or remove them.

`--system-site-packages` lets the venv use the camera, OpenCV and GPIO packages
installed with apt.

## Wiring

`actuator.pin_numbering` in `config.json` is `"physical"`, so pins are header
positions (pin 1 = 3.3V, top-left). Set it to `"bcm"` to use GPIO numbers instead.

| Signal | Physical pin | GPIO |
| --- | --- | --- |
| ENA (speed, PWM) | 12 | 18 |
| IN1 (direction A) | 16 | 23 |
| IN2 (direction B) | 18 | 24 |
| Limit switch (to GND, internal pull-up) | 11 | 17 |

## Reading the code

The code is black 5×7 dot-matrix text (HD44780 LCD font) on white, for example:

```
TROVAN UNIQUE
0007A0CF1D
```

`core/ocr.py` reads it like this:

1. **Ink mask.** Each pixel is compared with the average of its neighbourhood
   (`threshold_block_px`, `threshold_offset`), so uneven lighting doesn't matter.
2. **Text blobs.** The ink is grown by `dot_join_px` so each character's dots join
   up. Blobs between `min_char_height_px` and `max_char_height_px` tall are text.
   Neighbouring characters may have merged.
3. **Level.** The text's tilt (up to `max_skew_degrees`) is measured and rotated out.
4. **Split.** Blobs are cut into characters at blank columns. Characters that really
   touch are cut on an even grid, `char_pitch_ratio` × height apart.
5. **Font match.** Each character's 5×7 dots are compared with 0–9 and A–F. It counts
   only if at least `min_glyph_match`% of dots agree **and** it beats the next-best
   character by `min_glyph_margin` points (one dot is 2.9). Otherwise it's `?`, so an
   ambiguous character is never guessed.
6. **Code.** Characters are grouped into lines, ignoring blobs much taller or shorter
   than the line. The first run of matched characters that fits `code_pattern`
   (10 hex characters) is the code. The `TROVAN UNIQUE` header never fits.

This replaced Tesseract, which on test images of this font read the code right at
most 1 time in 6.

### Tuning

Tick **Debug** under the Scan button. After each scan it shows, for every read:
- the ink mask the reader analysed, with each character boxed (green = matched the
  font, red = didn't). Tap it to open it full size.
- each line's text, and every character's best match and score. Characters below
  `min_glyph_match` are struck through.

What to adjust, by what the mask shows:

| Mask shows | Change |
| --- | --- |
| Characters split into several boxes | Raise `dot_join_px` |
| Neighbouring characters merged into one box | Lower `dot_join_px` |
| Specks or shadows counted as ink | Raise `threshold_offset` |
| Faint dots missing | Lower `threshold_offset` |
| Characters not boxed at all | Check `min_char_height_px` / `max_char_height_px` against their size |
| Several characters in one box | Check `char_pitch_ratio` (spacing ÷ character height) |
| Right characters struck through, small margin | Lower `min_glyph_margin` a little |

The setting is remembered per phone. `python -m testing.test_ocr` shows the same
thing continuously, without scanning.

## Scan sequence

1. Extend until the limit switch closes (error if not within `max_extend_seconds`).
2. Wait `reverse_pause_seconds`, then retract for `retract_seconds`.
3. Read fresh camera frames until the same code has been read `scan.required_matches`
   times, up to `scan.read_attempts` frames.
4. Save the code to the history. Otherwise report "Unsure" (some reads, but not
   enough agreeing) or "No code detected".

The sequence is in `ScanController._scan` in `main.py`.

## API

| Method | Path | Returns |
| --- | --- | --- |
| `GET` | `/api/state` | `busy`, `status`, `current` detection, `history_version` |
| `GET` | `/api/history` | `version` and `entries` (newest first) |
| `POST` | `/api/history/clear` | Deletes the history |
| `GET` | `/api/names` | `version` and `names` (ID → name) |
| `POST` | `/api/names` | Body `{"code": "<ID>", "name": "<name>"}` sets a name; a blank name removes it |
| `POST` | `/api/scan` | 202 when a scan starts, 409 if one is already running |
| `GET` | `/api/debug` | Latest scan's reader settings and every read (lines, characters, match scores) |
| `GET` | `/api/debug/image?scan=<id>&attempt=<n>` | PNG of the ink mask analysed on that read |
| `GET` | `/stream.mjpg` | Live camera feed |
