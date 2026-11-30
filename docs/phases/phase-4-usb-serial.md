# Phase 4 — USB Serial Transport

**Status:** ✅ Done. The real robot (micro:bit V2 on a Motion:bit) is controlled from the
GUI over a USB cable; an unplugged cable is detected at once and the robot's watchdog
stops the motors within about 1 second.

## Using it

1. Flash the MicrobitHub firmware (see [phase 3](phase-3-firmware.md)) and plug the micro:bit in.
2. Close MakeCode and any serial monitor: only one program can open the port.
3. `python -m microbithub` → Transport **USB serial** → Device **COM5  micro:bit** → **Connect**.

The Device list shows only micro:bits (USB vendor ID `0x0D28`), so other COM ports
don't clutter it. Press **⟳** after plugging a micro:bit in. With several micro:bits
(a classroom), pick the port; the device name in the terminal (`MicrobitHub-zituz`)
tells the robots apart.

## Files

| File | Purpose |
|------|---------|
| `src/microbithub/transport/serial.py` | `SerialTransport`, `list_microbits()` |
| `src/microbithub/gui/connection_bar.py` | Device picker + ⟳, shown only for transports that have devices |
| `src/microbithub/gui/main_window.py` | `USB serial` transport and its device lister |
| `tests/serial_fakes.py` | `FakeSerial`: a pyserial-like port with the simulator behind it |
| `tests/test_transport_serial.py` | Transport + session over `FakeSerial` (chunking, UTF-8, unplug, errors) |
| `tests/test_gui_usb.py` | Device picker, connect/drive/disconnect and unplug in the window |

## Design

```
asyncio loop (qasync)                         threads
──────────────────────                        ───────────────────────────────
DeviceSession ── send_line ──► writer executor (1 thread) ──► serial.write
     ▲                                                           │ USB
     └─ _emit_line ◄─ LineBuffer ◄─ call_soon_threadsafe ◄─ reader thread ◄─ serial.read
                                                                 │
                         _emit_disconnect ◄─ read/write fails ◄──┘ (cable unplugged)
```

- **pyserial with threads instead of pyserial-asyncio** (the original plan):
  pyserial-asyncio polls on Windows, is barely maintained and doesn't fit qasync's loop.
  A reader thread plus a single writer thread works on every event loop; the traffic is tiny.
- One writer thread keeps lines whole and in order, and a stalled port (1 s write
  timeout) never blocks the GUI.
- `LineBuffer` (from phase 1) reassembles lines and UTF-8 characters split across reads.
- **Unplug:** `read` fails → the transport closes the port and calls
  `_emit_disconnect()` once → the session shows *Connection lost*. A deliberate
  Disconnect is not reported.
- Opening errors are explained: *"COM5 is in use by another program (close MakeCode,
  serial monitors or another MicrobitHub)"*, *"no micro:bit found on USB"* …

### Session changes found with the real robot

| Problem | Fix |
|---------|-----|
| Latency showed **0 ms**: the asyncio clock on Windows ticks every ~15.6 ms and a USB round trip is 2–4 ms | Heartbeat RTT measured with `time.perf_counter()` |
| A micro:bit keeps its state between connections. If it was still E-stopped, motor commands were refused while the GUI showed STOP | A `NAK:<id>,ESTOP` marks the session E-stopped, so the button turns into **RESUME** |
| After an earlier session ended, the robot's watchdog is tripped; a command sent right after connecting raced the first heartbeat and got `NAK:M1,WATCHDOG` | `connect()` sends the first heartbeat before the session becomes READY |

## Tests

| Check | Result |
|-------|--------|
| `pytest` (simulator behind `FakeSerial`, GUI with fake ports) | 154 passed |
| Robot: connect over USB, auto-detected COM5 | Connected in ~50 ms, 9 cards |
| Robot: heartbeat round trip | 2–4 ms (median 3 ms) |
| Robot, from the GUI: drive M1 both ways | ✔ (watched) |
| Robot, from the GUI: STOP → `VAL:M1:0` + RESUME button; motor SET refused while stopped; RESUME | ✔ |
| Robot, from the GUI: Disconnect sends `SET:M1:0` before closing | ✔ |
| Robot: device already E-stopped at connect → RESUME button appears | ✔ |
| Robot: **pull the USB cable with M1 running** | PC noticed within 48 ms of the last heartbeat; wheel stopped within ~1 s (watched) |

## Not covered yet
- Motor channels other than M1, and servos, on hardware (the demo program declares M1, M2, S1).
- macOS / Linux ports (`/dev/tty.usbmodem*`, `/dev/ttyACM*`): the code is portable, but only Windows was tested.
