# MicrobitHub (MakeCode extension)

Needs a **micro:bit V2**: with Bluetooth, the program does not fit in a V1's flash.

Connects a micro:bit + Cytron **Motion:bit** robot to the MicrobitHub desktop
dashboard over **USB serial** or **Bluetooth UART**.

* Cards declared in your program appear on the dashboard automatically.
* **Safety:** motors stop 1 second after the dashboard goes silent (watchdog),
  stop immediately on the dashboard's **STOP** button (Space key), and stop when
  the Bluetooth link drops. Servo and motor limits are enforced on the micro:bit.

## Add it to a project

1. Open <https://makecode.microbit.org> → **New Project**.
2. **Extensions** → paste the URL of this folder on GitHub, e.g.
   `https://github.com/Iffwat/ElviraMicrobitHub/firmware/makecode`
   (or copy `pxt.json`, `protocol.ts`, `hub.ts` and `main.ts` into the project in
   JavaScript mode, then add the `bluetooth` and
   `github:cytrontechnologies/pxt-motionbit` extensions).
3. Project settings (gear icon) → **No Pairing Required** for Bluetooth.
   (The extension asks for this too, but check it on older editors.)

Adding this extension removes the **radio** blocks: Bluetooth and radio cannot
be used together on the micro:bit.

## Quick start: no cards needed

A program with only **start MicrobitHub** already works: when no cards were
added, it shows the micro:bit itself on the dashboard (no wiring needed):

```blocks
microbithub.start()
```

| Card | Shows |
|------|-------|
| A, B, LOGO | buttons A and B and the touch logo, as lights |
| P0, P1, P2 | the three big pins, analog 0..1023 (rewirable from the dashboard) |
| TEMP, LIGHT | temperature (°C) and light level (0..255) |
| ACC_X, ACC_Y, ACC_Z | tilt / acceleration in mg |
| LEDS | a text box: what you type scrolls across the LEDs |

To keep these and add your own cards too, put **add basic micro:bit cards**
before your other "add ... card" blocks. See `firmware/examples/basic`.

## Example

A complete, commented robot program is in `firmware/examples/robot` of the
MicrobitHub repository. In short:

```blocks
microbithub.addMotor(HubMotor.M1, "Left wheel")
microbithub.addMotor(HubMotor.M2, "Right wheel")
microbithub.addServo(HubServo.S1, "Gripper", 90, 20, 160, 5)
microbithub.addInput(HubInputKind.Analog, "A1", HubPin.P0, "Light sensor")
microbithub.addOutput(HubOutputKind.Digital, "D2", HubPin.P12, "Headlight")
microbithub.addText("T2", HubTextDirection.FromDashboard, "Message")
microbithub.start()

microbithub.onTextReceived("T2", function (text) {
    basic.showString(text)
})
```

Declare the cards, then call **start MicrobitHub**. Cards can also be added
later; the dashboard sees them on its next connect.

## Blocks

| Group | Blocks |
|-------|--------|
| Setup | start · add basic micro:bit cards · add motor / servo / input / output / text / sensor / gauge / sound / joystick card |
| Actions | run motor · set servo · set card value · set text card · play / stop sound · log to dashboard |
| Values | card value · card text · joystick x / y · emergency stop active · dashboard connected |
| Events | on card changed · on text received · on emergency stop |

* **Input cards** linked to a pin are read 20 times per second; changes are
  sent (analog changes of 5 or less are skipped to save bandwidth).
* **Output cards** linked to a pin follow the dashboard: digital on/off, PWM,
  or a push button (1 while held).
* **Sensor cards** send temperature, light level, compass heading,
  acceleration, buttons A / B or logo touch automatically. The compass asks for calibration on first use.
* **Wiring from the dashboard** (firmware 0.2.0): the dashboard can move a card
  to another port or pin without reflashing, e.g. motor card M1 to port M3, or
  input card A1 from P1 to P2. The card keeps its name, so blocks like
  `run motor M1` follow it. The micro:bit forgets this when it restarts; the
  dashboard sends the layout's wiring again on every connect.

## Protocol

Text lines, protocol v2, the same over USB (115200 baud) and Bluetooth UART.
Type them in a serial monitor to test without the dashboard:

```
HELLO:2        →  HELLO:2,MicrobitHub-<name>,0.2.0
SYNC           →  CARD:… lines, PIN:<id>,<port> lines, then SYNCED:<count>
SET:M1:120     →  ACK:M1
MAP:M1,M3      →  PIN:M1,M3   (or NAK:M1,<reason>; a taken port swaps)
ESTOP          →  VAL:M1:0, EVT:ESTOP
```

Full message list: `docs/phases/phase-1-core-simulator.md` in the MicrobitHub repository.
