# Phase 3 — Firmware v2 (MakeCode extension)

**Status:** ✅ Done. Compiles with MakeCode (CI), passes all conformance scenarios in the simulator and the Node harness, and passes the hardware check on a real micro:bit V2 on the robot (12 passed, 1 skipped).

**micro:bit V2 only.** With Bluetooth, the V1 build was 15 KB too big for flash, so
`pxt.json` sets `"disablesVariants": ["mbdal"]`.

The micro:bit side is a MakeCode extension in `firmware/makecode/`. It speaks
protocol v2 exactly like `SimTransport`. This is checked by a shared set of
conformance scenarios that both the simulator and the firmware logic must pass.

## Files

| File | Purpose |
|------|---------|
| `firmware/makecode/pxt.json` | Extension manifest: depends on `core`, `bluetooth`, `pxt-motionbit`; asks for "No Pairing Required" |
| `firmware/makecode/protocol.ts` | Pure string helpers: checksum (UTF-8 XOR), escaping, line parsing, integer and decimal parsing |
| `firmware/makecode/hub.ts` | Device logic **without hardware calls**: cards, HELLO / SYNC / HB / SET / ESTOP / RESUME, NAK reasons, watchdog, streaming with deadband |
| `firmware/makecode/main.ts` | Blocks plus hardware binding: Motion:bit motors and servos, pins, built-in sensors, USB serial and Bluetooth UART |
| `firmware/makecode/test.ts` | Example program (the simulator's demo robot), compiled by `pxt build` |
| `firmware/makecode/README.md` | Extension help shown in MakeCode |
| `firmware/conformance/scenarios.txt` | **Golden scenarios**: input lines and the exact expected replies |
| `firmware/host/` | Node harness that runs `protocol.ts` + `hub.ts` against the scenarios with a fake clock |
| `tests/test_firmware_conformance.py` | Runs the same scenarios against `SimTransport` |
| `src/microbithub/devtools/hwcheck.py` | Runs the same scenarios against a real micro:bit over USB serial |

```
scenarios.txt ──► tests/test_firmware_conformance.py ──► SimTransport (Python)   ✔ 13/13
             └──► firmware/host (Node)                ──► hub.ts + protocol.ts    ✔ 13/13 (CI)
```

Keeping `hub.ts` free of hardware calls is what makes it testable on a PC.
`main.ts` only attaches `apply` callbacks (motor, servo target, pin write) and
the `send` function.

## Behaviour (same as the simulator)

| Feature | Details |
|---------|---------|
| Handshake | `HELLO:2` → `HELLO:2,MicrobitHub-<device name>,0.1.0` (the device name tells robots apart in a classroom) |
| Sync | `CARD:` for every card in declaration order, current value as start, then `SYNCED:<n>` |
| Set | Checksum optional. `ACK`, plus `VAL` with the stored value if it was clamped. `NAK` reasons: `UNKNOWN`, `READ_ONLY`, `ESTOP` and `WATCHDOG` (each plus a `VAL` to correct the slider), `BAD_VALUE` |
| Text | Unescaped on arrival; `TEXT_OUT` also logs `<id> received text: …` |
| E-stop | `ESTOP`: running motors to 0 (`VAL` each), `EVT:ESTOP`; motor `SET`s refused until `RESUME`. Servos and outputs still work. |
| Watchdog | Armed by the first `HB`. 1000 ms without `HB` → motors to 0, `EVT:WATCHDOG` (once until the next `HB`). Until that `HB`, motor `SET`s from the PC get `NAK:<id>,WATCHDOG`; servos, outputs and the robot's own program are not blocked. |
| Streaming | 20 Hz, changes only, after `SYNC`. Analog input and gauge use a deadband of 5. |
| Bad lines | `LOG:Rejected line: …`; device-to-PC messages sent to it: `LOG:Ignored <TAG>` |

**Firmware-only extras** (not in the simulator; they don't change any reply):
- Bluetooth disconnect → motors stop immediately, without waiting for the watchdog.
- Replies go back on the link the last line came from (USB or Bluetooth).
- Serial buffers are raised to 128 bytes (the micro:bit default of 20 truncates long lines).
- Servo smoothing: optional delay in ms per degree; limits are checked before smoothing.
- Program blocks (`run motor`, `set card value` …) update the dashboard. During
  E-stop, `run motor` keeps the motor at 0.

## Blocks

See [`firmware/makecode/README.md`](../../firmware/makecode/README.md). In short:
add motor / servo / input / output / text / sensor / gauge / sound / joystick
cards, `start MicrobitHub`, actions (run motor, set servo, set value, play
sound, log), values (card value / text, joystick x/y, E-stop active,
dashboard connected) and events (card changed, text received, emergency stop).

Compared with MakerLink:
- **Free card IDs:** card IDs are text, so any ID works, not only M1–M4, S1–S8, A1–A8, D1–D8 and T1–T4.
- **Pin linking:** a pin is linked once when the card is added, instead of calling read/write blocks in a `forever` loop.
- **Events instead of polling:** "on card changed" and "on text received" replace the read-and-clear text reporter.
- **Safety:** adds the watchdog, E-stop, ACK/NAK and checksums.

## Running the checks

```powershell
pytest tests/test_firmware_conformance.py     # simulator side (runs in normal pytest)

cd firmware/host                              # firmware side (needs Node 18+)
npm install
npm test                                      # PASS/FAIL per scenario
```

CI runs both, plus a real MakeCode compile (`firmware-makecode` job:
`pxt target microbit`, `pxt install`, `pxt build`).

## Hardware test

Everything up to here runs without a micro:bit. The hardware test replays the
same `scenarios.txt` over USB serial against the real board.

**1. Get the firmware .hex.** Each CI run uploads `microbithub-firmware-<sha>`
(Actions run page → Artifacts): the demo robot from `test.ts`, built for
micro:bit V2.

**2. Flash it.** Plug in the micro:bit and drag the `.hex` onto the `MICROBIT` drive.

**3. Run the check** (close MakeCode and any serial monitor first, since they hold the port):

```powershell
pip install -e .        # pyserial is a main dependency since phase 4
python -m microbithub.devtools.hwcheck            # finds the micro:bit (USB VID 0D28)
python -m microbithub.devtools.hwcheck COM5 -v    # name the port, print every line
python -m microbithub.devtools.hwcheck --only watchdog
```

It asks you to lift the robot first, because M1/M2 turn and S1 moves. Before each
scenario it resets the micro:bit with a serial break, so every scenario starts on
a freshly booted device. If your board doesn't reset that way, use
`--manual-reset` (it asks you to press the reset button) or a longer `--boot-time`.

Compared with the simulator run:

| Difference | Why |
|------------|-----|
| Scenarios with `!` steps are **skipped** (sensor streaming) | The PC can't change a pin. Check streaming by hand in phase 4's GUI. |
| `VAL` lines from input cards (A1, D1, T1) are ignored, and their start value in `CARD` lines isn't compared | Floating pins and the program's `uptime` text change on their own |
| Replies are awaited up to `--timeout` (1 s), then 150 ms more | Real serial latency; the extra time still catches surplus replies |

The runner itself is tested against the simulator with moving sensors
(`tests/test_hwcheck.py`), so a failure on hardware points at the firmware or the link.

**4. Check by hand.** With the dashboard sending heartbeats (phase 4), set a
motor, then unplug the USB cable or close the app: the motor must stop within
about 1 second (watchdog). The `watchdog` scenario checks the same thing automatically.

### Status

1. ~~Compile with MakeCode~~: done (`firmware-logic` and `firmware-makecode` CI jobs).
2. ~~Hardware check tool~~: done (`microbithub.devtools.hwcheck`, `.hex` CI artifact).
3. ~~Run it on a micro:bit V2~~: done on 2026-11-30, **12 passed, 0 failed, 1 skipped** on the robot
   (the streaming scenario, which needs `!` steps).
4. Phase 4 then connects to it from the GUI over USB.

**Robot test (2026-11-30, micro:bit on the Motion:bit, motors on M1 and M3, no servo):**
the hardware check passes (12 passed, 1 skipped), and M1 was watched driving forward,
stopping, reversing, stopping instantly on `ESTOP`, and stopping by itself 1 s after the
heartbeats stopped. Not covered yet: M3 and servos (the demo program has M1, M2 and S1),
and the Bluetooth link (phase 5).

### Bug found on the robot: motors restarted after the watchdog

The first robot run accidentally sent a single heartbeat. The watchdog stopped M1 after
1 s as designed, but it trips only once until the next `HB`, so later motor `SET`s were
accepted and ran with **no heartbeat at all** until stopped by hand. A dashboard that
freezes but keeps its serial port open could do the same.

Fix (simulator and firmware): while the watchdog is tripped, motor `SET`s from the PC get
`NAK:<id>,WATCHDOG` plus `VAL:<id>:0`, like during E-stop; the next `HB` clears it. Covered
by the scenario *watchdog refuses motor commands until the next heartbeat*, and confirmed on
the robot by replaying the original sequence (both later commands refused, M1 stayed still).

### Bug found on hardware: module state was not initialized
### Bug found on hardware: module state was not initialized

The first flash answered nothing on USB. Boot markers showed the program crashed
in `addServo`: `main.ts`'s module variables (`let servoCards = [...]` and the rest)
were still `undefined` when `test.ts` called the blocks, because in the extension's
own build the program's top-level code runs before those initializers. The Node
harness can't catch this because it doesn't run `main.ts`.

Fix: module state in `main.ts` is declared without initializers and created by
`ensureState()` on first use (from `theHub()` and the event blocks). `protocol.ts`
keeps its hex digits in a local instead of a module constant. **Rule for firmware
code: no module-level `let`/`const` with non-literal initializers; create state lazily.**

## Known differences
- `SET:M1:4.5` rounds to 5 on the micro:bit; Python rounds halves to even (4).
  The PC always sends whole numbers, so this never happens in practice.
- Rejected-line `LOG` texts differ in wording; the scenarios only compare the
  `Rejected line:` / `Ignored` prefix.
