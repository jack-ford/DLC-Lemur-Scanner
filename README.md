# Lemur Scanner

Lemur Scanner is a contact-free way for keepers at the Duke Lemur Center to identify which mouse lemur is in a training box. It was designed and built by Daniel Gonzalez, Jack Ford, Sujay Korada, Alishba Saddiq, and Lilly Lakireddy for EGR 101 at Duke University. A keeper taps **Scan** on their phone, and the box reads the lemur's implanted microchip and shows its ID and name.

![Final prototype](media/Final_Prototype_Right.JPG)

This repository holds the software that runs the scanner, the CAD files for the enclosure, and photos of the final prototype.

## Overview

The Duke Lemur Center identifies mouse lemurs during training by having staff hold a microchip scanner up to them. Mouse lemurs are small and move quickly, so it is hard to get the scanner close enough to read the chip every time, and reaching in with a scanner can upset the animals.

Our solution uses the Lemur Center's own Trovan LI-560 reader. The reader slots into a custom enclosure that is mounted in the lemur cage, over the entrance to the tunnels that connect the cages. Lemurs pass under the reader on their way through, so nobody has to handle them or chase them with a scanner. A Raspberry Pi Zero 2 W inside the box presses the reader's button, reads the ID off its screen with a camera, and serves a web page that keepers open on their phone to run a scan and see the result.

## Project Goals

- Identify the lemur reliably, without staff touching or approaching it
- Reuse the Trovan LI-560 reader the Lemur Center already has
- Be quick to install and easy to use for keepers
- Keep out of the way of normal husbandry tasks
- Be durable and easy to clean

## Hardware

![Prototype, left side](media/Final_Prototype_Straight.JPG)

The enclosure is 3D-printed: a housing, a lid, an upper tray that holds the reader, a holder for the linear actuator, a presser that pushes the reader's scan button, and a battery holder. The models are in [`cad/`](cad).

Inside the box:

- **Raspberry Pi Zero 2 W** runs the scanner and hosts the web page.
- **Linear actuator** with a motor driver and a limit switch, which presses the reader's button.
- **Pi camera** pointed at the reader's screen.
- **Trovan LI-560** reader, which reads the lemur's microchip.
- **Battery holder** for powering the box.

### Wiring

`actuator.pin_numbering` in `config.json` is `"physical"`, so pins are header positions (pin 1 = 3.3V, top-left). Set it to `"bcm"` to use GPIO numbers instead.

| Signal | Physical pin | GPIO |
| --- | --- | --- |
| ENA (speed, PWM) | 12 | 18 |
| IN1 (direction A) | 16 | 23 |
| IN2 (direction B) | 18 | 24 |
| Limit switch (to GND, internal pull-up) | 11 | 17 |

## How a scan works

1. The actuator extends until the limit switch closes, pressing the reader's button (error if not within `max_extend_seconds`).
2. It waits `reverse_pause_seconds`, then retracts for `retract_seconds`.
3. The camera reads fresh frames of the reader's screen until the same ID has been read `scan.required_matches` times, up to `scan.read_attempts` frames.
4. The ID is saved to the history. Otherwise the page reports "Unsure" (some reads, but not enough agreeing) or "No code detected".

The sequence is in `ScanController._scan` in `main.py`.

### Reading the screen

The reader shows the ID as black 5×7 dot-matrix text, for example:

```
TROVAN UNIQUE
0007A0CF1D
```

`core/ocr.py` reads it without Tesseract (which read this font right at most 1 time in 6). It thresholds the image against the local average so uneven lighting doesn't matter, joins each character's dots into a blob, levels any tilt, splits the blobs into characters, and matches each one's dots against 0–9 and A–F. A character only counts if it matches well **and** clearly beats the next-best match, so an ambiguous character becomes `?` instead of a guess. The first 10-character hex run is the ID.

To tune it, tick **Debug** under the Scan button. After each scan it shows the image the reader analysed with every character boxed (green = matched, red = didn't), and each character's match scores. `python -m testing.test_ocr` shows the same thing continuously. The settings are in the `reader` section of `config.json`.

## Using the scanner

On the Pi, from the repo root with the venv active:

```sh
python main.py
```

Then open `http://<pi-hostname>.local:8000` on a phone on the same network.

- **Scan** (middle): the latest ID and a button to run a scan.
- **Camera**: swipe right for the live view of the reader's screen.
- **History**: swipe left for past scans, newest first.

**Names.** Tick **Names** (under Debug) to show lemur names. A named ID shows its name in large text with the ID underneath. Use **Add name** / **Edit name** on the Scan screen or beside a History entry. Names are saved in `data/names.json`, so they survive restarts and clearing the history.

## Repository structure

```text
EGR101/
├── main.py       # The app: scan controller and web control panel
├── config.json   # Every pin, timing and tuning value
├── core/         # Camera, OCR, actuator, history and names
├── utils/        # Config loading, logging and the small HTTP server
├── static/       # Web pages, styles and scripts
├── testing/      # Hardware tests, one per part
├── cad/          # 3D models of the enclosure
└── media/        # Photos of the final prototype
```

`data/history.json` and `data/names.json` are created on the Pi when first needed and are not in git.

## Setup

```sh
sudo apt install -y --no-install-recommends git python3-venv python3-picamera2 \
    python3-opencv python3-numpy python3-gpiozero python3-lgpio
python3 -m venv --system-site-packages .venv
source .venv/bin/activate
```

No pip packages are needed. `--system-site-packages` lets the venv use the camera, OpenCV and GPIO packages installed with apt.

### Hardware tests

Each part can be tested on its own. Run them with `-m` from the repo root, and stop `main.py` first, because only one program can use the camera and GPIO pins at a time.

```sh
python -m testing.test_camera     # live feed only
python -m testing.test_ocr        # live feed with characters boxed, and what the reader sees
python -m testing.test_actuator   # press Enter for one actuator cycle
```

## API

| Method | Path | Returns |
| --- | --- | --- |
| `GET` | `/api/state` | `busy`, `status`, `current` detection, `history_version` |
| `GET` | `/api/history` | `version` and `entries` (newest first) |
| `POST` | `/api/history/clear` | Deletes the history |
| `GET` | `/api/names` | `version` and `names` (ID → name) |
| `POST` | `/api/names` | Body `{"code": "<ID>", "name": "<name>"}` sets a name; a blank name removes it |
| `POST` | `/api/scan` | 202 when a scan starts, 409 if one is already running |
| `GET` | `/api/debug` | Latest scan's reader settings and every read |
| `GET` | `/api/debug/image?scan=<id>&attempt=<n>` | PNG of the image analysed on that read |
| `GET` | `/stream.mjpg` | Live camera feed |

## Acknowledgments

Thank you to the keepers and staff of the Duke Lemur Center for the problem, their feedback, and the use of their Trovan reader. Thank you to our professors, TAs, engineering consults, and anybody else who has helped us in the process.
