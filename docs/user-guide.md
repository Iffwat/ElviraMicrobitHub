# MicrobitHub user guide

MicrobitHub is a dashboard on the PC for a **micro:bit V2** robot (with a Cytron
**Motion:bit** for motors and servos). The micro:bit program decides which controls
appear: every "add … card" block makes a card on the dashboard. You then drive motors,
move servos, switch outputs and watch sensors, over **Bluetooth** or a **USB cable**.

## 1. Install the app

**Windows (recommended):** download from the
[Releases page](https://github.com/Iffwat/ElviraMicrobitHub/releases):

- `MicrobitHub-vX.Y.Z-setup.exe`: an installer. It needs no administrator rights,
  adds MicrobitHub to the Start menu and can be removed in *Settings → Apps*.
- `MicrobitHub-vX.Y.Z-windows-x64.exe`: the same app as one file, without
  installing (handy on a USB stick).

Windows may show **"Windows protected your PC"** because the app is not code-signed
yet: click **More info → Run anyway**.

**From source (any OS with Python 3.12+):**

```powershell
pip install -e .
python -m microbithub
```

## 2. Put the program on the micro:bit

1. Open <https://makecode.microbit.org> → **New Project**.
2. Add the extension: **JavaScript** → **Explorer** → **pxt.json** → **Edit Settings
   As text**, and set:

   ```json
   "dependencies": {
       "core": "*",
       "bluetooth": "*",
       "microbithub": "github:Iffwat/ElviraMicrobitHub/firmware/makecode"
   },
   ```

   (No `"radio"`: radio and Bluetooth can't be used together.)
3. Simplest program: one block, **start MicrobitHub**. It shows the micro:bit's
   buttons, pins, temperature, light and tilt. For a robot, start from
   [`firmware/examples/robot`](../firmware/examples/robot/README.md).
4. Gear icon → **Project Settings** → **No Pairing Required**.
5. **Download** and copy the `.hex` file onto the **MICROBIT** drive.

All blocks are listed in the [block reference](blocks.md).

## 3. Connect

1. Start MicrobitHub.
2. Choose how to connect in the bar at the top:
   - **Bluetooth**: wait a few seconds for the scan, pick `BBC micro:bit [name]`.
     Nothing to pair in Windows settings.
   - **USB serial**: plug in the cable, pick the micro:bit's port.
   - **Simulator**: a pretend robot, to try the app without hardware.
3. Press **Connect**. The cards appear, and the status shows the round-trip time.

If the link drops, MicrobitHub reconnects by itself (about one minute of attempts).
The robot stops its motors on its own within 1 second when the dashboard goes quiet.

## 4. The cards

| Card | What you do |
|------|-------------|
| Motor | Drag the slider (−255 back … 255 forward), or press **◀ Rev**, **■ Stop**, **Fwd ▶**. |
| Servo | Drag the slider to an angle, or press **Min**, **Center**, **Max**. The micro:bit keeps it within its limits. |
| Analog input | A live chart of the pin (0–1023). |
| Digital input | A light: on = 1. |
| Output | A switch (digital), a slider (PWM) or a hold button. |
| Text | A status line from the micro:bit, or a box to type in (**Enter** or **Send**). |
| Sensor / gauge | A number or bar that updates by itself. |
| Sound | Shows what the micro:bit asked the PC to play. |
| Joystick | Drag the dot; release and it returns to the middle. |

## 5. Emergency stop

Press **Space**, the red **STOP** button, or gamepad button **B / ○**. All motors go
to 0 and stay blocked until you press **RESUME**.

## 6. Driving with the keyboard or a gamepad

Hold **W A S D** (W forward, S back, A / D turn), or use a gamepad's left stick or
D-pad. It drives the first joystick card, or else the first two motors (left +
right). Let go and the robot stops. The **Drive** menu turns keyboard and gamepad
driving on or off, picks the cards to drive and sets the top speed.

Keys are ignored while you type in a text box, in edit mode and during a replay.

## 7. Arrange the dashboard (edit mode)

**View → Edit layout** (**Ctrl+E**). Then:

- **drag** a card to move it, drag its **corner** to resize it;
- **double-click** to rename it;
- **right-click** for size, *Hide in run mode*, *Invert direction* (a motor that
  turns the wrong way) and **Wiring**.

**Wiring** moves a card to another port or pin without reflashing, for example
motor M1 to port M3, or an input from P1 to P2. The card keeps its name, so the
blocks still work.

**File → Save layout** (**Ctrl+S**) saves names, sizes, wiring and drive settings in
a `.mhub.json` file. MicrobitHub reopens the last layout and sends its wiring to the
robot on every connect. **View → Reset layout** goes back to the defaults.

## 8. Logging, recording and replay

- **File → Start CSV log…**: every value with a timestamp, to open in Excel.
- **File → Start recording…** (**Ctrl+R**): saves the session as a `.mhubrec` file.
- **File → Replay a recording…**: plays it back on the dashboard, without a robot.

## 9. Themes

**View → Theme**: System, Light or Dark.

## Troubleshooting

| Problem | Try |
|---------|-----|
| The micro:bit isn't in the Bluetooth list | Check **No Pairing Required** was set before downloading. Press reset on the micro:bit. If Windows paired it earlier, remove it in *Settings → Bluetooth*. Close other apps using it (MakeCode tab, phone app). |
| No USB port listed | Use a data cable (some only charge). Close MakeCode's "Connect device" (WebUSB) and other serial monitors. |
| "Bad line …" in the terminal | The micro:bit sent something the dashboard could not read. Update the extension in MakeCode (refresh icon next to *microbithub* in the Explorer), download again, and report the full line if it stays. |
| A new block is missing in MakeCode | MakeCode keeps the extension version it first downloaded: click refresh next to *microbithub* in the Explorer, or re-add it. |
| A motor turns the wrong way | Edit mode → right-click the card → *Invert direction*. |
| No sound | Check the PC volume. Without sound support, MicrobitHub falls back to the system beep. |
| Windows SmartScreen blocks the app | **More info → Run anyway** (the app isn't code-signed yet). |

**Help → User guide** (**F1**) opens this page.
