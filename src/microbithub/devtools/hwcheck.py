"""Run the conformance scenarios against a real micro:bit over USB serial.

Phase 3 hardware test. Flash the firmware (the demo robot from
firmware/makecode/test.ts), plug the micro:bit in, then::

    pip install -e ".[hw]"
    python -m microbithub.devtools.hwcheck            # finds the micro:bit
    python -m microbithub.devtools.hwcheck COM5 -v    # or name the port

Before each scenario, the micro:bit is reset (a serial break makes the DAPLink
interface chip reset it), so every scenario starts from a freshly booted device,
like the simulator and the Node harness do.

Differences from the simulator run, all because this is real hardware:

- Scenarios with ``!`` steps are skipped (the PC cannot change a sensor).
- Input cards (analog / digital in, text to dashboard) report whatever the pins
  and the program produce, so their ``VAL`` lines are ignored and their start
  value in ``CARD`` lines is not compared.
- Replies are collected until the expected number has arrived, then for a short
  extra time so unexpected extra replies are still caught.
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from microbithub.devtools.conformance import (
    DEFAULT_SCENARIOS,
    Scenario,
    compare,
    load_scenarios,
)

BAUD = 115200
#: micro:bit DAPLink USB vendor ID.
MICROBIT_VID = 0x0D28
#: Card kinds whose value comes from the robot, not from the PC.
INPUT_KINDS = {"ANALOG_IN", "DIGITAL_IN", "TEXT_IN"}


class Link(Protocol):
    """A line link to a device (a serial port, or a fake in tests)."""

    def write_line(self, line: str) -> None: ...

    def read_lines(self, seconds: float) -> list[str]:
        """Return the complete lines that arrive within ``seconds``."""
        ...

    def reset(self) -> None:
        """Restart the device and drop anything it sent before."""
        ...


@dataclass
class Timing:
    #: Longest wait for the expected replies after a step.
    reply_timeout: float = 1.0
    #: Extra listening time after the expected replies, to catch surplus lines.
    settle: float = 0.15


@dataclass
class Result:
    name: str
    status: str  # PASS, FAIL, SKIP
    errors: list[str] = field(default_factory=list)
    ignored: int = 0  # noise lines from input cards


# ----------------------------------------------------------------- scenarios


def skip_reason(scenario: Scenario) -> str | None:
    if any(step.kind == "!" for step in scenario.steps):
        return "changes a sensor from the PC ('!' step)"
    return None


def input_card_ids(scenarios: list[Scenario]) -> set[str]:
    """IDs of input cards, taken from the CARD lines the scenarios expect."""
    ids: set[str] = set()
    for scenario in scenarios:
        for step in scenario.steps:
            for want in step.expected:
                if want.startswith("CARD:"):
                    fields = want[5:].split(",")
                    if len(fields) > 1 and fields[1] in INPUT_KINDS:
                        ids.add(fields[0])
    return ids


def loosen(want: str) -> str:
    """Do not compare the start value of input cards in a CARD line."""
    if want.startswith("CARD:"):
        fields = want[5:].split(",")
        if len(fields) > 2 and fields[1] in INPUT_KINDS:
            fields[2] = "{any}"
            return "CARD:" + ",".join(fields)
    return want


def is_noise(line: str, inputs: set[str]) -> bool:
    if not line.startswith("VAL:"):
        return False
    return line[4:].split(":", 1)[0] in inputs


# -------------------------------------------------------------------- runner


def collect(
    link: Link,
    want: int,
    min_time: float,
    timing: Timing,
    inputs: set[str],
) -> tuple[list[str], int]:
    """Read replies: at least ``min_time``, until ``want`` replies, then ``settle``."""
    got: list[str] = []
    ignored = 0
    start = time.monotonic()
    hard_end = start + min_time + timing.reply_timeout
    settle_end: float | None = None
    while True:
        now = time.monotonic()
        if settle_end is None and now - start >= min_time and len(got) >= want:
            settle_end = now + timing.settle
        end = min(settle_end or hard_end, hard_end)
        if now >= end:
            return got, ignored
        for line in link.read_lines(min(0.02, end - now)):
            if is_noise(line, inputs):
                ignored += 1
            else:
                got.append(line)


def run_scenario(link: Link, scenario: Scenario, inputs: set[str], timing: Timing) -> Result:
    result = Result(scenario.name, "PASS")
    link.reset()
    for i, step in enumerate(scenario.steps):
        min_time = 0.0
        if step.kind == ">":
            link.write_line(step.arg)
        elif step.kind == "~":
            min_time = int(step.arg) / 1000
        expected = [loosen(w) for w in step.expected]
        got, ignored = collect(link, len(expected), min_time, timing, inputs)
        result.ignored += ignored
        error = compare(f"step {i + 1} ({step.kind} {step.arg})", got, expected)
        if error:
            result.errors.append(error)
    if result.errors:
        result.status = "FAIL"
    return result


def run_all(
    link: Link,
    scenarios: list[Scenario],
    timing: Timing | None = None,
    report: Callable[[Result], None] | None = None,
) -> list[Result]:
    timing = timing or Timing()
    inputs = input_card_ids(scenarios)
    results = []
    for scenario in scenarios:
        reason = skip_reason(scenario)
        if reason:
            result = Result(scenario.name, "SKIP", [reason])
        else:
            result = run_scenario(link, scenario, inputs, timing)
        results.append(result)
        if report:
            report(result)
    return results


# --------------------------------------------------------------- serial link


class SerialLink:
    """USB serial link to a micro:bit (needs pyserial: ``pip install -e .[hw]``)."""

    def __init__(
        self,
        port: str,
        *,
        boot_time: float = 2.0,
        manual_reset: bool = False,
        log: Callable[[str], None] | None = None,
    ) -> None:
        import serial  # imported here so the rest of the module works without it

        self._serial = serial.Serial(port, BAUD, timeout=0)
        self._buffer = b""
        self.boot_time = boot_time
        self.manual_reset = manual_reset
        self.log = log

    def close(self) -> None:
        self._serial.close()

    def write_line(self, line: str) -> None:
        if self.log:
            self.log(f"  > {line}")
        self._serial.write((line + "\n").encode("utf-8"))
        self._serial.flush()

    def read_lines(self, seconds: float) -> list[str]:
        end = time.monotonic() + seconds
        lines: list[str] = []
        while True:
            chunk = self._serial.read(self._serial.in_waiting or 1)
            if chunk:
                self._buffer += chunk
                while b"\n" in self._buffer:
                    raw, self._buffer = self._buffer.split(b"\n", 1)
                    line = raw.decode("utf-8", errors="replace").rstrip("\r")
                    if self.log:
                        self.log(f"  < {line}")
                    lines.append(line)
            if lines or time.monotonic() >= end:
                return lines
            time.sleep(0.002)

    def reset(self) -> None:
        if self.manual_reset:
            input("Press the reset button on the back of the micro:bit, then Enter: ")
        else:
            self._serial.send_break(0.1)
        time.sleep(self.boot_time)
        self._serial.reset_input_buffer()
        self._buffer = b""


def find_microbit() -> str | None:
    from serial.tools import list_ports

    for port in list_ports.comports():
        if port.vid == MICROBIT_VID:
            return port.device
    return None


# ----------------------------------------------------------------------- CLI


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m microbithub.devtools.hwcheck",
        description="Run the protocol conformance scenarios against a micro:bit over USB.",
    )
    parser.add_argument("port", nargs="?", help="serial port, e.g. COM5 (default: find it)")
    parser.add_argument("--scenarios", type=Path, default=DEFAULT_SCENARIOS)
    parser.add_argument("--only", help="run only scenarios whose name contains this text")
    parser.add_argument(
        "--boot-time", type=float, default=2.0, help="seconds to wait after a reset (default 2.0)"
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=1.0,
        help="longest wait for replies after each step (default 1.0)",
    )
    parser.add_argument(
        "--manual-reset",
        action="store_true",
        help="ask you to press reset instead of sending a serial break",
    )
    parser.add_argument(
        "-y", "--yes", action="store_true", help="do not ask before driving the motors"
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="print every line")
    args = parser.parse_args(argv)

    try:
        import serial  # noqa: F401
    except ImportError:
        print('pyserial is missing. Install it with: pip install -e ".[hw]"', file=sys.stderr)
        return 2

    scenarios = load_scenarios(args.scenarios)
    if args.only:
        scenarios = [s for s in scenarios if args.only.lower() in s.name.lower()]
        if not scenarios:
            print(f"No scenario name contains {args.only!r}.", file=sys.stderr)
            return 2

    port = args.port or find_microbit()
    if not port:
        print("No micro:bit found. Plug it in, or name the port (e.g. COM5).", file=sys.stderr)
        return 2

    if not args.yes:
        print("The motors on M1 and M2 will turn and the servo on S1 will move.")
        input("Lift the robot so the wheels are off the table, then press Enter: ")

    link = SerialLink(
        port,
        boot_time=args.boot_time,
        manual_reset=args.manual_reset,
        log=print if args.verbose else None,
    )
    print(f"micro:bit on {port}, {len(scenarios)} scenarios\n")

    def report(result: Result) -> None:
        note = f"  ({result.ignored} sensor updates ignored)" if result.ignored else ""
        print(f"{result.status}  {result.name}{note}")
        for error in result.errors:
            print(f"      {error}")

    try:
        results = run_all(link, scenarios, Timing(reply_timeout=args.timeout), report)
    finally:
        link.close()

    counts = {s: sum(r.status == s for r in results) for s in ("PASS", "FAIL", "SKIP")}
    print(f"\n{counts['PASS']} passed, {counts['FAIL']} failed, {counts['SKIP']} skipped")
    return 0 if counts["FAIL"] == 0 and counts["PASS"] > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
