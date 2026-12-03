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
- **Battery**, in a holder that hangs outside the cage and connects to the box by a cable.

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

## Installation

1. Lay the box flat with the top facing up.
2. Remove the lid and insert the scanner.
3. Make sure the scanner fits snugly in the button shelf and that the lever arm rests on the button.
4. Close the lid.
5. Attach the scanner box by its L brackets above a tunnel entrance, using zip ties.
6. Connect the cable and pass it through the cage wiring.
7. Hang the battery holder outside the cage.
8. Connect the battery and turn it on.

The scanner starts by itself when the Pi powers on.

## Using the scanner

1. On a phone or computer on the same network, open `http://10.194.209.59:8000`.
2. Tap **Scan**. The box presses the reader's button and shows the lemur's ID.
3. To make lemurs easier to recognize, add a name to an ID with **Add name**. A named ID then shows its name in large text, with the ID underneath.

Swipe right for the **Camera** (a live view of the reader's screen), or left for the **History** of past scans, newest first. Names are saved on the Pi, so they survive restarts and clearing the history.


## Acknowledgments

Thank you to the keepers and staff of the Duke Lemur Center for the problem, their feedback, and the use of their Trovan reader. Thank you to our professors, TAs, engineering consults, and anybody else who has helped us in the process.
