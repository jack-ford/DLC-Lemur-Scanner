# EGR101 rig

Raspberry Pi camera stream with digit OCR, plus a linear actuator that extends
until it hits a limit switch and then retracts.

## Layout

| Path | What it is |
| --- | --- |
| `main.py` | Runs everything: camera + OCR web stream, with the actuator alongside |
| `core/pi_camera.py` | Camera only: plain live stream, for checking focus and framing |
| `core/pi_ocr.py` | Camera + OCR web stream, no actuator |
| `core/pi_actuator.py` | Actuator and limit switch only, no camera |
| `utils/config.py` | Loads and validates `config.json` |
| `utils/streaming.py` | Shared HTTP/MJPEG streaming and logging setup |
| `config.json` | Every pin, timing and tuning value |
| `templates/` | HTML pages served by the web streams |

Each module in `core/` runs on its own, and `main.py` imports them to run them together.

## Running

On the Pi, from the repo root:

```sh
sudo apt install python3-picamera2 python3-opencv python3-gpiozero tesseract-ocr
pip install pytesseract
python3 main.py                # everything
python3 -m core.pi_camera      # camera only
python3 -m core.pi_ocr         # camera + OCR
python3 -m core.pi_actuator    # actuator only
```

The `core` scripts must be run with `-m` from the repo root so they can import `utils`.

For the web streams, open `http://<pi-ip-address>:8000` in a browser. For the
actuator, press Enter in the terminal to run one cycle.

## Wiring

`actuator.pin_numbering` in `config.json` is `"physical"`, so pins are header
positions (pin 1 = 3.3V, top-left). Set it to `"bcm"` to use GPIO numbers instead.

| Signal | Physical pin | GPIO |
| --- | --- | --- |
| ENA (speed, PWM) | 12 | 18 |
| IN1 (direction A) | 16 | 23 |
| IN2 (direction B) | 18 | 24 |
| Limit switch (to GND, internal pull-up) | 11 | 17 |

## Actuator cycle

Each press of Enter extends the actuator until the limit switch closes, waits
`reverse_pause_seconds`, then retracts for `retract_seconds`. If the switch isn't
reached within `max_extend_seconds`, the motor stops and an error is logged.
