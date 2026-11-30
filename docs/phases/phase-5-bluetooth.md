# Phase 5 — Bluetooth (BLE) Transport

**Status:** ✅ Done. The robot (micro:bit V2 on a Motion:bit) is driven from the GUI over
Bluetooth with no pairing; losing the link stops the motors within 1 s, and the GUI
reconnects by itself.

## Using it

1. Flash the MicrobitHub firmware (it asks for **No Pairing Required**).
2. `python -m microbithub` → Transport **Bluetooth** → wait for the scan (~4 s) →
   Device **micro:bit [zituz]** → **Connect**.
3. ⟳ scans again. The name in brackets (`zituz`) is the one the micro:bit shows when
   it scrolls its name, so robots in a classroom can be told apart; strongest signal first.

If the link drops (robot reset, switched off, out of range) the window shows
*Reconnecting… (n/20)* and tries every 3 s for a minute. **Stop reconnecting** cancels.
A deliberate Disconnect never reconnects. (This works for USB too: replug the cable.)

## Files

| File | Purpose |
|------|---------|
| `src/microbithub/transport/ble.py` | `BleTransport`, `scan_microbits()`, `utf8_chunks()` |
| `src/microbithub/gui/main_window.py` | Bluetooth transport, background scan, auto-reconnect |
| `src/microbithub/gui/connection_bar.py` | "Scanning…", "Reconnecting…", **Stop reconnecting** |
| `firmware/makecode/main.ts` | BLE input read and split into lines by the firmware itself (`pumpBle`) |
| `tests/ble_fakes.py` | Fake bleak client with the simulator behind it (both UUID layouts) |
| `tests/test_transport_ble.py` | Transport + session over the fake client |
| `tests/test_gui_ble.py` | Background scan, reconnect, give up, stop reconnecting |

## What the hardware taught us

Every rule in `ble.py` comes from a measurement on the robot (micro:bit V2, Windows 11,
Intel Bluetooth, bleak 3.1).

| Finding | Consequence |
|---------|-------------|
| The micro:bit **swaps Nordic's UUIDs**: the PC writes to `…0003` and receives *indications* on `…0002` | Characteristics are picked by property (writable / notifying), so both layouts work |
| After a reflash/reset, Windows' **cached GATT table** made discovery fail (*"The parameter is incorrect"*) | `winrt={"use_cached_services": False}`, discovery limited to the UART service; connect takes ~1 s |
| Disconnecting **without unsubscribing** left Windows holding the link (status *CONNECTED*) for minutes, and the micro:bit stopped advertising | `stop_notify` before `disconnect`: the robot advertises again after ~3.5 s, every time (3/3) |
| Firmware: **two lines in one BLE packet** came back 25/40; `uartReadUntil` even merged `HB:19` and `HB:99` into `HBHB…` | Firmware reads all buffered bytes (`uartReadBuffer`) in a queued handler and splits the lines itself, keeping partial lines (and split UTF-8) for the next packet: 20/20 |
| The micro:bit can **answer only ~30 lines/s** over BLE (one indication per connection event). Three sliders (60 ACKs/s) blocked its handler: corrupted lines, heartbeats >1 s late, **watchdog tripped mid-drive** | Send queue: max **20 lines/s**; a newer `SET` for a card replaces an unsent one; heartbeats first (never twice in a row); lines packed into one 20-byte write |
| Windows uses a 15 ms connection interval; asking for *throughput optimized* didn't raise throughput but cut the link timeout from 9.6 s to 2 s | Requested on connect (best effort) |

### Load test (session over BLE, sliders streaming at 20 values/s each for 5 s)

| | Before the send queue | After |
|---|---|---|
| 1 slider | — | 0 errors, RTT median 48 ms |
| 2 sliders | 59/75 ACKs, checksum errors | 0 errors, commits ACKed, RTT 58 ms |
| 3 sliders | corrupted lines, `NAK WATCHDOG`, commits refused | 0 errors, commits ACKed, RTT 64 ms (202 superseded values dropped) |

Motor `SET`s carry a checksum, so even before the fix a corrupted line was rejected,
never applied with a wrong value.

## Tests

| Check | Result |
|-------|--------|
| `pytest` (fake bleak client, GUI scan/reconnect) | 177 passed |
| USB hardware check after the firmware change | 12 passed, 1 skipped |
| Robot: scan → connect over BLE, no pairing | ~1–2 s, 9 cards |
| Robot: heartbeat round trip | ~30 ms idle, 48–64 ms under load |
| Robot, from the GUI: drive M1, Space = E-stop, RESUME | ✔ (watched) |
| Robot, from the GUI: press the micro:bit's reset button while connected | *Connection lost* → reconnected automatically (watched) |
| Robot: **kill the dashboard process** while M1 runs over BLE | M1 = 0 measured **0.82 s** after the kill (polled over USB) |

## Not covered yet
- Long-range / weak-signal behaviour and several robots at once.
- macOS / Linux Bluetooth stacks (bleak supports them; only Windows was tested).
- Text card messages longer than ~60 bytes over BLE (the micro:bit's receive buffer is 61 bytes).
