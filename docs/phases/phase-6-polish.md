# Phase 6 — Polish

**Status:** ✅ Done in software and against the simulator (272 tests, 94 of them new). Not yet
tried on the robot or with a real gamepad; see *Not covered yet*.

## What's new

| Feature | Where | How |
|---------|-------|-----|
| **Layout profiles** | File → Open / Save layout (Ctrl+O / Ctrl+S) | `.mhub.json`, checked with pydantic on load. The last layout and theme are remembered between runs. |
| **Edit mode** | View → Edit layout (Ctrl+E) | Drag a card to move it, drag its corner to resize (1–3 × 1–3 grid units), double-click to rename, right-click for size / invert / hide / reset. Controls are locked while editing. |
| **Wiring** | Right-click a card in edit mode → Wiring | Move a card to another Motion:bit port or pin without reflashing: motor M1 → port M3, input A1 → P2. See *Wiring* below. |
| **Invert direction** | Right-click a motor in edit mode | For a motor wired the other way round. The card, WASD and gamepad all keep "forwards" = forwards; only the value sent to the micro:bit flips. |
| **CSV logging** | File → Start CSV log… | One row per value change: `elapsed_s,time,card,label,type,value`. Starts with every current value. |
| **Record / replay** | File → Start recording… (Ctrl+R), File → Replay a recording… | `.mhubrec` (JSON lines). A replay plays through the normal window as if a robot were connected; controls are locked. |
| **Bundled sounds** | SOUND card | `SIREN`, `CHIME`, `BEEP` play offline (Qt Multimedia). Other names fall back to the system beep. |
| **Themes** | View → Theme | System (platform look), Light, Dark (Fusion style, same on every PC). Charts follow the theme. |
| **Joystick card** | `JOYSTICK` cards | Drag pad sending `x,y` (-100..100); springs back to `0,0` (with ACK) on release. |
| **Keyboard driving** | Hold **W A S D** | Drives the first joystick card, else the first two motors (arcade mix: left = y + x, right = y − x). W+A curves gently. |
| **Gamepad driving** | Left stick or D-pad | Same target as the keyboard. Button **B / ○** = emergency stop. pygame's joystick module, polled every 20 ms. |
| **Drive menu** | Drive | Keyboard / gamepad on/off, what is driven (auto, a joystick card, any motor pair), top speed 25–100 %. Saved in the layout. |

## Wiring (rewire without reflashing)

The blocks set each card's port (`add motor card M1`, `add input card A1 read from P1`).
If the robot is wired differently, pick the port on the dashboard instead of changing the
program: edit mode → right-click the card → **Wiring** → port. Card titles show the pin or
port when it isn't the card's own name: "Light sensor (A1) · pin P0", "Left wheel (M1) · port M3".

- The card keeps its **name**; only the port changes. Blocks (`run motor M1`, `card A1
  value`), the layout, the drive target and WASD all keep working.
- Allowed ports (checked **on the micro:bit**): motors M1–M4, servos S1–S8, analog input
  P0–P2, other pin cards P0, P1, P2, P9, P12–P16 (the pins the blocks offer).
- A port already used by another card **swaps** the two when each can use the other's
  port (e.g. left/right motors wired the wrong way round). Otherwise it is refused, and
  the menu shows the port as "(used by …)".
- Motors and outputs involved are set to **0 before moving**, so nothing keeps running on
  the old port. A servo goes to its current angle on the new channel; the servo left on
  the old channel holds its position.
- Wiring is saved in the layout (`"port": "M3"`). The micro:bit forgets it when it
  restarts, so the dashboard sends it again on every connect (and when a layout is
  opened). Running the robot **without** the dashboard uses the block wiring.
- Needs firmware **0.2.0** (reflash once). Older firmware doesn't report ports, so the
  Wiring menu doesn't appear.

Protocol: the PC sends `MAP:<id>,<port>` (with checksum); the micro:bit answers
`PIN:<id>,<port>` (plus a second `PIN` for the card it swapped with) or
`NAK:<id>,<reason>` (`UNKNOWN`, `NO_PORT`, `BAD_PORT`, `PORT_IN_USE`). During sync it
sends `PIN:<id>,<port>` for every wired card, before `SYNCED`. Nine new conformance
scenarios cover the rules; the simulator and the firmware logic run the same file.

Example program: [`firmware/examples/robot`](../../firmware/examples/robot/README.md), a commented robot
using every card type, and [`firmware/examples/basic`](../../firmware/examples/basic/README.md),
only **start MicrobitHub** (CI compiles both against the extension in the same commit).

## Basic micro:bit cards

A program that adds no cards gets the micro:bit itself on the dashboard: `start()` calls
`addBasicCards()` (also a block, **add basic micro:bit cards**, to combine it with other
cards). It adds buttons A / B and the touch logo (DIGITAL_IN cards without a pin, fed from
the new sensor kinds `ButtonA`, `ButtonB`, `LogoTouch`), analog inputs P0–P2 (rewirable),
temperature, light level, acceleration X / Y / Z, and a LEDS text box that scrolls on the
LED matrix. The compass is left out because its first read starts the calibration game.

## Driving safety

- Driving only touches its target while there is input. Back at the centre it sends 0
  **with ACK** once, then leaves the cards alone (sliders work normally).
- The robot gets 0 when every key is released, the window loses focus, the gamepad is
  unplugged, the link is lost, edit mode starts, E-stop is pressed or the target changes.
- Keys are ignored while a text box has focus (typing "wasd" types it), with Ctrl/Alt held
  (Ctrl+S still saves), in edit mode and during a replay. Key releases are always taken, so
  a key can't stay stuck down.
- Keyboard changes are sent with ACK; gamepad movement streams without ACK, at most one
  update per card every 50 ms (inside the 20 lines/s BLE budget from phase 5, whose send
  queue also drops superseded values).
- The firmware watchdog is unchanged: if the PC stops, the robot stops within 1 s.

## File formats

**Layout** (`*.mhub.json`) — defaults are left out:

```json
{
  "format": "microbithub-profile",
  "version": 1,
  "name": "Line follower",
  "cards": [
    {"id": "A1", "cols": 3},
    {"id": "M1", "title": "Left", "invert": true},
    {"id": "T1", "hidden": true}
  ],
  "drive": {"target": "motors", "left": "M1", "right": "M2", "speed": 60}
}
```

Card order = list order; cards the micro:bit declares that aren't listed come after, in
declaration order. Cards listed but not on this micro:bit are kept (a layout can be loaded
before connecting, or shared between slightly different robots). Unknown keys, out-of-range
sizes, duplicate IDs etc. are refused with a message naming the field; nothing is applied.

**Recording** (`*.mhubrec`):

```
{"format": "microbithub-recording", "version": 1, "device": "...", "firmware": "...", "cards": ["CARD:M1,MOTOR,0,-255,255,Left", ...]}
{"t": 0.051, "line": "VAL:A1:515"}
{"t": 0.120, "line": "LOG:hello"}
```

Only device state lines (`CARD`, `VAL`, `LOG`, `EVT`) are recorded; values the PC set are
recorded as `VAL` too, so a replay shows the sliders move.

## Files

| File | Purpose |
|------|---------|
| `src/microbithub/core/profile.py` | `Profile`, `CardLayout`, `DriveSettings` (pydantic), load / save |
| `src/microbithub/core/logger.py` | `CsvLogger`, `Recorder`, `read_recording()` |
| `src/microbithub/transport/replay.py` | `ReplayTransport`: a recording that answers like a micro:bit |
| `src/microbithub/gui/card_grid.py` | Layout state, ordering, sizes, titles, hidden cards, inverted motors, edit mode |
| `src/microbithub/gui/cards/base.py` | Grid-unit sizes, locked state, `EditOverlay` (drag, resize grip, drop marker) |
| `src/microbithub/gui/cards/joystick.py` | Joystick drag pad |
| `src/microbithub/gui/drive.py` | `DriveController` (target, mixing, safety), `KeyboardDriveFilter` |
| `src/microbithub/input/gamepad.py` | `GamepadPoller`, pygame backend, dead zone |
| `src/microbithub/gui/sounds.py` | `SoundPlayer` (Qt Multimedia, beep fallback) |
| `src/microbithub/gui/theme.py` | System / Light / Dark |
| `src/microbithub/devtools/make_sounds.py` | Synthesises `assets/sounds/*.wav` (our own sounds, no licence issues) |
| `src/microbithub/gui/main_window.py` | Menus, edit banner, status bar (drive target, gamepad, ● REC / CSV / ▶ REPLAY), wiring on connect |
| `firmware/makecode/hub.ts`, `main.ts` | `MAP` / `PIN`, port rules, hardware follows `card.port` (firmware 0.2.0) |
| `src/microbithub/transport/sim.py`, `core/protocol.py`, `core/session.py` | `MAP` / `PIN` in the simulator, protocol and `DeviceSession.set_port()` |

New dependencies: `pydantic>=2.7`, `pygame>=2.6`. The sound files are package data, and
`packaging/build.ps1` adds `--collect-data microbithub` so the `.exe` gets them.

## Tests

| File | Covers |
|------|--------|
| `tests/test_profile.py` | Round trip, compact output, 10 kinds of bad file, assignment validation |
| `tests/test_logger.py` | CSV rows, record → read back, bad recordings, replay through a real `DeviceSession` |
| `tests/test_gui_layout.py` | Order / size / title / hidden from a profile, move / resize / rename / reset, inversion both ways (also asymmetric ranges), edit-mode locking, held button released on entering edit mode, overlay mouse resize and rename |
| `tests/test_drive.py` | Target choice, arcade mix, keyboard curve, ACK rules, stop on disable / target change, keyboard over gamepad, dead zone, gamepad poller (E-stop edge, unplug, broken backend) |
| `tests/test_wiring.py` | `MAP`/`PIN` lines, port rules, session move / swap / refuse / retry, titles, Wiring menu, reset keeps wiring, window rewire → saved → re-applied after reconnect, layout wiring, refused wiring reported |
| `tests/test_gui_phase6.py` | Whole window on the simulator: WASD drive and stop, typing doesn't drive, focus loss stops, edit mode stops, inverted motor from a profile, save / open layout (bad file not applied), CSV log, record → replay, settings remember theme + layout, fake gamepad drive + E-stop + unplug |

Measured: switching theme takes 8–63 ms (no risk to the 1 s watchdog); with no gamepad the
pygame poll costs ~2 µs.

## Changes from the plan
- Theme is an app preference (remembered with the last layout), not part of a layout file.
- Edit mode resizes in grid units (1–3 columns × 1–3 rows) rather than free pixels, so
  layouts look the same on every screen.
- The drive target defaults to a joystick card when there is one, else two motors; the
  plan only mentioned the joystick card, but most student robots declare just motors.
- Gamepad B / ○ is an extra E-stop.

## Not covered yet
- **Firmware 0.2.0 not yet compiled or flashed here** (no Node / pxt on this PC): CI runs
  the firmware logic against the scenarios and builds the `.hex`. Then flash it and run
  `python -m microbithub.devtools.hwcheck` (the rewiring scenarios move M1 to M3/M4 for a
  moment, so lift the wheels).
- **Robot test**: WASD / gamepad over USB and BLE on the real robot, and the 20 lines/s
  BLE budget with two motors streaming from a gamepad.
- **Real gamepad**: only a fake backend is tested (no pad was attached). Axis numbering
  differs between pads; the left stick is assumed to be axes 0/1.
- Audio on Linux CI isn't exercised (tests use a fake player; the bundled files are
  checked to exist).
- Replay speed is 1× in the GUI (`ReplayTransport(speed=…)` supports others).
