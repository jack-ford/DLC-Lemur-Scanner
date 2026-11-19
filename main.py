#!/usr/bin/env python3
import socketserver
import threading
import time
from http import server

import cv2
import numpy as np
import pytesseract
from gpiozero import DigitalOutputDevice, PWMOutputDevice
from picamera2 import Picamera2
from libcamera import Transform

PORT = 8000
RESOLUTION = (640, 480)
OCR_INTERVAL = 0.5     # seconds between OCR runs
MIN_CONFIDENCE = 60    # ignore words Tesseract is unsure about (0-100)

# Pin numbers are physical header positions (pin 1 = 3.3V, top-left)
USE_PHYSICAL_PINS = True
ENA_PIN = 12           # speed (PWM)       -> GPIO18 (hardware PWM)
IN1_PIN = 10           # direction A       -> GPIO15 (UART RX: disable serial!)
IN2_PIN = 16           # direction B       -> GPIO23
ACTUATOR_SPEED = 1.0
STROKE_TIME = 1.3

SCALE = 2          # upscale so digits are ~30-40 px tall
PAD = 20           # white border so text never touches the edge
OCR_CONFIG = "--oem 1 --psm 6 -c tessedit_char_whitelist=0123456789"

PAGE = b"""<html><head><title>Pi OCR</title></head>
<body style="margin:0;background:#000;color:#ccc;font-family:sans-serif;
             display:flex;flex-direction:column;align-items:center;gap:8px">
<div>Camera</div>
<img src="/stream.mjpg" style="max-width:100%;height:auto">
<div>Preprocessed (what Tesseract sees)</div>
<img id="bin" src="/binary.png" style="max-width:100%;height:auto;background:#fff">
<script>
setInterval(function () {
  document.getElementById("bin").src = "/binary.png?" + Date.now();
}, 500);
</script>
</body></html>"""


latest_frame = None            # newest raw camera frame (BGR)
latest_jpeg = None             # newest annotated frame, JPEG-encoded
latest_binary_png = None       # newest preprocessed (binary) frame, PNG-encoded
ocr_boxes = []                 # [(x, y, w, h, text), ...] from the last OCR run
lock = threading.Lock()
jpeg_ready = threading.Condition()
stop_event = threading.Event()


def _pin(n):
    return f"BOARD{n}" if USE_PHYSICAL_PINS else n


class LinearActuator:
    """Drives one actuator through ENA (PWM speed) and IN1/IN2 (direction)."""

    def __init__(self, ena, in1, in2):
        self.ena = PWMOutputDevice(_pin(ena), frequency=1000)
        self.in1 = DigitalOutputDevice(_pin(in1))
        self.in2 = DigitalOutputDevice(_pin(in2))

    def extend(self, speed=ACTUATOR_SPEED):
        self.in1.on()
        self.in2.off()
        self.ena.value = speed

    def retract(self, speed=ACTUATOR_SPEED):
        self.in1.off()
        self.in2.on()
        self.ena.value = speed

    def stop(self):
        self.ena.value = 0
        self.in1.off()
        self.in2.off()

    def close(self):
        self.stop()
        for dev in (self.ena, self.in1, self.in2):
            dev.close()


def actuator_loop(actuator):
    """Background thread: extend, wait STROKE_TIME, retract, wait, repeat."""
    extending = True
    while not stop_event.is_set():
        if extending:
            actuator.extend()
        else:
            actuator.retract()
        extending = not extending
        stop_event.wait(STROKE_TIME)
    actuator.stop()


def preprocess(frame):
    """Turn a color frame into a clean black-and-white image for OCR.

    Uses the red channel (dark ink vs. bright orange/pink background) and an
    adaptive threshold so uneven lighting doesn't split the image into
    bright and dark halves the way a single global threshold does.
    """
    red = frame[:, :, 2]
    red = cv2.resize(red, None, fx=SCALE, fy=SCALE, interpolation=cv2.INTER_CUBIC)
    red = cv2.GaussianBlur(red, (3, 3), 0)
    binary = cv2.adaptiveThreshold(red, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                   cv2.THRESH_BINARY, 101, 12)
    binary = cv2.morphologyEx(binary, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    return cv2.copyMakeBorder(binary, PAD, PAD, PAD, PAD, cv2.BORDER_CONSTANT, value=255)


def run_ocr(binary):
    """Return word boxes (in original-frame coordinates) and the full recognized text."""
    data = pytesseract.image_to_data(
        binary, config=OCR_CONFIG, output_type=pytesseract.Output.DICT
    )
    boxes, words = [], []
    for i, word in enumerate(data["text"]):
        word = word.strip()
        if word and float(data["conf"][i]) >= MIN_CONFIDENCE:
            # undo the padding and upscaling applied in preprocess()
            x = (data["left"][i] - PAD) // SCALE
            y = (data["top"][i] - PAD) // SCALE
            w = data["width"][i] // SCALE
            h = data["height"][i] // SCALE
            boxes.append((x, y, w, h, word))
            words.append(word)
    return boxes, " ".join(words)


def ocr_loop():
    """Background thread: OCR the latest frame every OCR_INTERVAL seconds."""
    global ocr_boxes, latest_binary_png
    while True:
        with lock:
            frame = None if latest_frame is None else latest_frame.copy()
        if frame is not None:
            binary = preprocess(frame)
            boxes, text = run_ocr(binary)

            ok, png = cv2.imencode(".png", binary)
            with lock:
                ocr_boxes = boxes
                if ok:
                    latest_binary_png = png.tobytes()
            if text:
                print(f"[OCR] {text}")
        time.sleep(OCR_INTERVAL)


def camera_loop(picam2):
    """Main capture loop: grab frames, draw OCR boxes, encode JPEG for the stream."""
    global latest_frame, latest_jpeg
    while True:
        frame = picam2.capture_array()
        with lock:
            latest_frame = frame
            boxes = list(ocr_boxes)

        annotated = frame.copy()
        for x, y, w, h, text in boxes:
            cv2.rectangle(annotated, (x, y), (x + w, y + h), (0, 255, 0), 2)
            cv2.putText(annotated, text, (x, max(y - 5, 12)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)

        ok, jpg = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 70])
        if ok:
            with jpeg_ready:
                latest_jpeg = jpg.tobytes()
                jpeg_ready.notify_all()


class StreamingHandler(server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(PAGE)))
            self.end_headers()
            self.wfile.write(PAGE)
        elif self.path == "/stream.mjpg":
            self.send_response(200)
            self.send_header("Cache-Control", "no-cache, private")
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=FRAME")
            self.end_headers()
            try:
                while True:
                    with jpeg_ready:
                        jpeg_ready.wait()
                        frame = latest_jpeg
                    self.wfile.write(b"--FRAME\r\n")
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Content-Length", str(len(frame)))
                    self.end_headers()
                    self.wfile.write(frame)
                    self.wfile.write(b"\r\n")
            except (BrokenPipeError, ConnectionResetError):
                pass
        elif self.path.startswith("/binary.png"):
            with lock:
                png = latest_binary_png
            if png is None:
                self.send_error(503, "No frame yet")
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(png)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(png)
        else:
            self.send_error(404)

    def log_message(self, *args):
        pass


class StreamingServer(socketserver.ThreadingMixIn, server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    picam2 = Picamera2()
    picam2.configure(picam2.create_video_configuration(
        main={"size": RESOLUTION, "format": "RGB888"}, 
        transform=Transform(hflip=1, vflip=1)))
    picam2.set_controls({"AfMode":2})
    picam2.start()

    actuator = LinearActuator(ENA_PIN, IN1_PIN, IN2_PIN)
    actuator_thread = threading.Thread(target=actuator_loop, args=(actuator,), daemon=True)

    threading.Thread(target=camera_loop, args=(picam2,), daemon=True).start()
    threading.Thread(target=ocr_loop, daemon=True).start()
    actuator_thread.start()

    try:
        print(f"Streaming on http://0.0.0.0:{PORT}  (Ctrl+C to stop)")
        StreamingServer(("", PORT), StreamingHandler).serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        actuator_thread.join(timeout=2)
        actuator.close()   # make sure the motor is off when the script exits
        picam2.stop()