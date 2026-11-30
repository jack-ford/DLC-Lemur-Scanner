# EGR101 rig

A Raspberry Pi scanner. Tap **Scan** on your phone: a linear actuator extends
until it hits a limit switch, then retracts, and the camera reads the code with
OCR. Every detected code is saved to a history.

## Layout

| Path | What it is |
| --- | --- |
| `main.py` | The app: scan controller plus the web control panel |
| `core/camera.py` | Camera capture and the live JPEG feed |
| `core/ocr.py` | Image preprocessing and Tesseract digit reading |
| `core/actuator.py` | Actuator motor driver and limit-switch cycle |
| `core/history.py` | Saved list of detected codes |
| `utils/config.py` | Loads and validates `config.json` |
| `utils/web.py` | Small HTTP server: pages, static files, JSON API, MJPEG streams |
| `testing/` | Hardware tests, one per part (see below) |
| `templates/`, `static/` | Web pages, styles and scripts |
| `config.json` | Every pin, timing and tuning value |
| `data/history.json` | Detection history, created on first scan (not in git) |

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

## Hardware tests

Each part can be tested on its own:

```sh
python -m testing.test_camera     # live feed only
python -m testing.test_ocr        # live feed with digits boxed, and what Tesseract sees
python -m testing.test_actuator   # press Enter for one actuator cycle
```

The test scripts must be run with `-m` from the repo root. Stop `main.py` first,
because only one program can use the camera and GPIO pins at a time.

## Pi setup

```sh
sudo apt install -y --no-install-recommends git python3-venv python3-picamera2 \
    python3-opencv python3-numpy python3-gpiozero python3-lgpio tesseract-ocr
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
pip install pytesseract
```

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

## OCR tuning

`ocr.threshold` in `config.json` picks how the image is cleaned up before Tesseract reads it:

- `"none"` (default): grayscale red channel, upscaled and lightly blurred. Tesseract
  turns it black-and-white itself.
- `"adaptive"`: black-and-white here first, tuned by `threshold_block_size` and
  `threshold_c`. Can cope better with uneven lighting, but can erase faint digits.

To see exactly what Tesseract is given, tick **Debug** under the Scan button. After
each scan it shows, for every OCR attempt:
- the exact image passed to Tesseract (tap it to open it full size)
- what was read
- every word Tesseract returned with its confidence. Words below `min_confidence`
  are struck through.

The setting is remembered per phone. `python -m testing.test_ocr` shows the same
image continuously, without scanning.

## Scan sequence

1. Extend until the limit switch closes (error if not within `max_extend_seconds`).
2. Wait `reverse_pause_seconds`, then retract for `retract_seconds`.
3. Read up to `scan.ocr_attempts` fresh camera frames until one contains a code.
4. Save the code to the history, or report "No code detected".

The sequence is in `ScanController._scan` in `main.py`.

## API

| Method | Path | Returns |
| --- | --- | --- |
| `GET` | `/api/state` | `busy`, `status`, `current` detection, `history_version` |
| `GET` | `/api/history` | `version` and `entries` (newest first) |
| `POST` | `/api/scan` | 202 when a scan starts, 409 if one is already running |
| `GET` | `/api/debug` | Latest scan's OCR settings and attempts (text, words, confidences) |
| `GET` | `/api/debug/image?scan=<id>&attempt=<n>` | PNG of exactly what Tesseract read on that attempt |
| `GET` | `/stream.mjpg` | Live camera feed |
