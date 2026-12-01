# MakeCode block reference

All blocks of the **MicrobitHub** extension (`firmware/makecode`, version 0.2.0).
They are in the blue **MicrobitHub** drawer in MakeCode. The JavaScript name is shown
under each block, for the JavaScript view.

Add the extension to a project as described in the
[extension README](../firmware/makecode/README.md#add-it-to-a-project), and remember
**Project Settings → No Pairing Required** for Bluetooth.

**Card IDs** are short names such as `A1` or `T2`: a letter, then letters, digits or
`_`, at most 16 characters. Blocks such as "card value" refer to a card by its ID.
Motor and servo cards are named after their port (`M1`, `S1`).

## Setup

Add cards first, then **start MicrobitHub**. Cards added later still work; the
dashboard sees them on its next connect.

| Block | JavaScript | What it does |
|-------|-----------|--------------|
| **start MicrobitHub** | `microbithub.start()` | Starts USB serial (115200 baud) and Bluetooth, the 1 s safety watchdog and sensor streaming. With no cards added, it adds the basic micro:bit cards. |
| **add basic micro:bit cards** | `microbithub.addBasicCards()` | Cards for the micro:bit itself (no wiring): A, B, LOGO (lights), P0–P2 (analog), TEMP, LIGHT, ACC_X/Y/Z, and LEDS (text that scrolls on the LEDs). |
| **add motor card** *M1* ⊕ label, max speed | `addMotor(HubMotor.M1, "Left wheel", 255)` | A slider −255…255 for a Motion:bit motor port M1–M4. *max speed* limits both directions. |
| **add servo card** *S1* ⊕ label, start, limits, move delay | `addServo(HubServo.S1, "Gripper", 90, 20, 160, 5)` | A slider for servo port S1–S8. The limits are enforced on the micro:bit. *move delay* (ms per degree) makes it move smoothly; 0 = jump. |
| **add** *analog/digital* **input card** *A1* **read from** *P0* ⊕ label | `addInput(HubInputKind.Analog, "A1", HubPin.P0, "Light")` | Reads the pin 20 times per second and sends changes: a chart (analog 0–1023, P0–P2 only) or a light (digital 0/1). With *no pin*, set it yourself with **set card value**. |
| **add** *analog/digital/push button* **output card** *D1* **write to** *P12* ⊕ label | `addOutput(HubOutputKind.Digital, "D1", HubPin.P12, "Lamp")` | A switch (digital), slider 0–1023 (analog PWM) or hold button (1 while held). With a pin it drives the pin; with *no pin*, react with **on card changed**. |
| **add text card** *T1* *direction* ⊕ label | `addText("T1", HubTextDirection.ToDashboard, "Status")` | *micro:bit → dashboard*: a status line set with **set text card**. *dashboard → micro:bit*: a text box, read with **on text received**. |
| **add sensor card** *E1* **showing** *sensor* ⊕ label | `addSensor("E1", HubSensor.Temperature, "Temp")` | Sends a built-in sensor automatically: temperature, light level, compass, acceleration X/Y/Z/strength, button A/B, logo touch. The compass asks for calibration (tilt to fill the screen) on first use. |
| **add gauge card** *G1* **from** *0* **to** *100* ⊕ label | `addGauge("G1", 0, 100, "Battery")` | A bar that your program fills with **set card value**. |
| **add sound card** *B1* ⊕ label | `addSound("B1", "Alarm")` | Lets the program play sounds on the PC (siren, chime, beep), with **play sound**. |
| **add joystick card** *J1* ⊕ label | `addJoystick("J1", "Drive")` | A 2-axis pad, x and y −100…100. W A S D and the gamepad move it. Read it with **joystick x / y**. |

⊕ = optional fields; click the **+** on the block to show them.

## Actions

| Block | JavaScript | What it does |
|-------|-----------|--------------|
| **run motor** *M1* **at speed** *n* | `runMotor(HubMotor.M1, 150)` | −255…255. Ignored during an emergency stop. Moves the card's slider too. |
| **set servo** *S1* **to** *n* ° | `setServo(HubServo.S1, 90)` | The card's limits still apply. |
| **set card** *id* **value to** *n* | `setValue("G1", 42)` | Any number card: gauge, input without pin, output. |
| **set text card** *id* **to** *text* | `setText("T1", "Ready")` | Shows text on a micro:bit → dashboard text card. |
| **play** *sound* **on sound card** *id* *once/loop* | `playSound("B1", HubSound.Siren, HubSoundMode.Once)` | Plays on the PC. *loop* repeats until **stop sound card**. |
| **stop sound card** *id* | `stopSound("B1")` | |
| **log** *text* **to dashboard** | `log("Bumper hit")` | A line in the dashboard's terminal (and CSV log / recording). |

## Values

| Block | JavaScript | Gives |
|-------|-----------|-------|
| **card** *id* **value** | `value("D1")` | The current number of a card (slider, switch, input, …). |
| **card** *id* **text** | `text("T2")` | The current text of a text card. |
| **joystick** *id* **x** / **y** | `joystickX("J1")`, `joystickY("J1")` | −100 (left / back) … 100 (right / forward). |
| **emergency stop active** | `isEstopped()` | True from STOP until RESUME. |
| **dashboard connected** | `isConnected()` | True while heartbeats arrive (within the last second). |

## Events

| Block | JavaScript | Runs when |
|-------|-----------|-----------|
| **on card** *id* **changed** (value) | `onValueChanged("H1", function (value) { … })` | The dashboard changes a number card (slider, switch, button). |
| **on text received on card** *id* (text) | `onTextReceived("T2", function (text) { … })` | Text arrives from the dashboard (text box or joystick). |
| **on emergency stop** | `onEmergencyStop(function () { … })` | STOP is pressed on the dashboard. The motors are already off. |

Handlers run in the background, so a slow one (such as **show string**) never
delays the replies to the dashboard.

## Built in, nothing to code

- **Watchdog**: the motors stop 1 s after the dashboard goes quiet.
- **Emergency stop**: STOP / Space on the dashboard sets all motors to 0 and blocks
  them until RESUME.
- **Bluetooth disconnect**: the motors stop at once.
- **Wiring from the dashboard**: edit mode → right-click a card → *Wiring* moves a
  card to another port or pin without reflashing. The card keeps its ID, so
  `run motor M1` follows it.

## Examples

- [`firmware/examples/basic`](../firmware/examples/basic/README.md): just
  **start MicrobitHub**.
- [`firmware/examples/robot`](../firmware/examples/robot/README.md): a commented
  robot using every card type.
