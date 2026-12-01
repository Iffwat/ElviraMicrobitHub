# MicrobitHub

[![CI](https://github.com/Iffwat/ElviraMicrobitHub/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Iffwat/ElviraMicrobitHub/actions/workflows/ci.yml)

A dashboard on the PC for a **micro:bit V2** robot (with a Cytron **Motion:bit**), over
**Bluetooth** or **USB**. The micro:bit program decides which controls appear: every
"add … card" block in MakeCode makes a card on the dashboard. Drive motors, move
servos, switch outputs, watch sensors, and drive with **W A S D** or a gamepad.
Inspired by MakerLink.

## Get started

1. **Install the app**: download `MicrobitHub-…-setup.exe` (or the single-file
   `.exe`) from [Releases](https://github.com/Iffwat/ElviraMicrobitHub/releases).
   No Python needed.
2. **Program the micro:bit** in [MakeCode](https://makecode.microbit.org) with the
   MicrobitHub extension (`firmware/makecode`). The smallest program is the single
   block **start MicrobitHub**.
3. **Connect**: pick Bluetooth or USB serial, press **Connect**.

Step by step: the [user guide](docs/user-guide.md). All blocks: the
[block reference](docs/blocks.md). Examples: [`firmware/examples`](firmware/examples).

## Features

- Cards for motors, servos, analog/digital inputs and outputs, text, sensors, gauges,
  sounds and a joystick; the micro:bit's own buttons, pins and sensors with no code
- Safety on the micro:bit: 1 s watchdog, emergency stop (Space), stop on disconnect
- Edit mode: move, resize, rename and hide cards; rewire ports and pins without reflashing
- Layouts saved as `.mhub.json`; CSV logging; record and replay sessions
- Keyboard and gamepad driving, offline sounds, light and dark themes
- Auto-reconnect over Bluetooth

## For developers

```powershell
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

python -m microbithub          # the GUI (pick Simulator to try it without hardware)
python -m microbithub --demo   # console demo against the simulated robot
pytest                         # tests
.\packaging\build.ps1          # build dist\MicrobitHub.exe (-Installer: also the setup)
```

**Status:** phases 0–7 done (core, simulator, GUI, firmware, USB, Bluetooth, polish,
packaging). See [`docs/`](docs/README.md) for the plan, one page per phase, and
[CI/CD](docs/devops.md).
