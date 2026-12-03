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

## Hardware

![Prototype, left side](media/Final_Prototype_Straight.JPG)

The enclosure is 3D-printed: a housing, a lid, an upper tray that holds the reader, a holder for the linear actuator, a presser that pushes the reader's scan button, and a battery holder. The models are in [`cad/`](cad).

Inside the box:

- **Raspberry Pi Zero 2 W** runs the scanner and hosts the web page.
- **Linear actuator** with a motor driver and a limit switch, which presses the reader's button.
- **Pi camera** pointed at the reader's screen.
- **Trovan LI-560** reader, which reads the lemur's microchip.
- **Battery**, in a holder that hangs outside the cage and connects to the box by a cable.

## Software

<p align="center">
  <img src="media/Website_Main.PNG" alt="Scan screen" width="45%">
  &nbsp;
  <img src="media/Website_History.PNG" alt="History screen" width="45%">
</p>

The Pi runs a small web server that hosts the control page, so keepers can run a scan from any phone or computer on the network. It starts by itself when the box powers on.

On each scan, the actuator presses the reader's button, and the camera reads the ID off the reader's screen. Off-the-shelf text recognition handled the reader's dot-matrix font poorly, so we wrote our own reader that matches each character's dots against the font. It only accepts an ID once several reads agree, and reports an unsure result rather than guessing. Each ID is saved to a history, along with any name a keeper gives it.

## Testing

We tested the prototype against each of our design criteria. It passed every test.

| Design criterion | Target | Test | Result |
| --- | --- | --- | --- |
| Display accuracy | ≥90% ID scanning accuracy over 30 trials (10 per ID) | Read 30 known RFID IDs with the camera and compare the website's output with the original IDs | Passed |
| Setup time | ≤10 min average over 5 trials | Time 5 non-expert trials from attaching the device to reaching scan-ready condition | Passed |
| Speed of display | ≤15 s over 30 trials (10 per ID) | Time 30 trials from when the Pi reads an ID to when it appears on the website | Passed |
| Prototype durability | 0 collisions, damage, unintended contact, or loss of function | Run the actuator for 20 cycles, then inspect internal parts for wear, movement, collisions, or failure | Passed |
| Safety for users | 0 sharp edges, exposed moving parts, pinch points, cuts, or puncture hazards | Inspect the fully closed device 3 times for sharp edges, pinch points, exposed moving parts, or loose hardware | Passed |

## Acknowledgments

Thank you to the keepers and staff of the Duke Lemur Center for the problem, their feedback, and the use of their Trovan reader. Thank you to our professors, TAs, engineering consults, and anybody else who has helped us in the process.
