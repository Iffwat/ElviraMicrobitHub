"""The hardware conformance runner (microbithub.devtools.hwcheck).

A real micro:bit is replaced by SimTransport running in a background thread,
with moving sensor values (animate=True) like real pins. No pyserial needed.
"""

from __future__ import annotations

import asyncio
import queue
import threading

import pytest

from microbithub.devtools import hwcheck
from microbithub.devtools.conformance import load_scenarios, parse_scenarios
from microbithub.transport.sim import SimTransport

FAST = hwcheck.Timing(reply_timeout=0.4, settle=0.06)


class SimLink:
    """hwcheck.Link backed by a SimTransport in its own event loop thread."""

    def __init__(self, *, animate: bool = True) -> None:
        self.animate = animate
        self.resets = 0
        self.extra: list[str] = []  # lines injected after the next reply
        self._lines: queue.Queue[str] = queue.Queue()
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()
        self._sim: SimTransport | None = None

    def _call(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout=5)

    def write_line(self, line: str) -> None:
        assert self._sim is not None
        self._call(self._sim.send_line(line))

    def read_lines(self, seconds: float) -> list[str]:
        lines: list[str] = []
        try:
            lines.append(self._lines.get(timeout=seconds))
            while True:
                lines.append(self._lines.get_nowait())
        except queue.Empty:
            pass
        if lines and self.extra:
            lines += self.extra
            self.extra = []
        return lines

    def reset(self) -> None:
        self.resets += 1
        if self._sim is not None:
            self._call(self._sim.disconnect())
        self._lines = queue.Queue()
        self._sim = SimTransport(animate=self.animate)
        self._sim.set_handlers(self._lines.put)
        self._call(self._sim.connect())

    def close(self) -> None:
        if self._sim is not None:
            self._call(self._sim.disconnect())
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=5)


@pytest.fixture
def link():
    link = SimLink()
    yield link
    link.close()


def test_simulator_passes_the_hardware_run(link):
    scenarios = load_scenarios()
    results = hwcheck.run_all(link, scenarios, FAST)
    failed = [(r.name, r.errors) for r in results if r.status == "FAIL"]
    assert failed == []
    skipped = {r.name for r in results if r.status == "SKIP"}
    assert skipped == {s.name for s in scenarios if hwcheck.skip_reason(s)}
    assert sum(r.status == "PASS" for r in results) >= 10
    assert link.resets == len(scenarios) - len(skipped)  # fresh device per scenario


def test_moving_sensors_are_ignored(link):
    (sync,) = [s for s in load_scenarios() if s.name == "handshake and card sync"]
    inputs = hwcheck.input_card_ids(load_scenarios())
    result = hwcheck.run_scenario(link, sync, inputs, FAST)
    assert result.status == "PASS", result.errors
    # Keep listening: the animated simulator streams input cards like real pins.
    link.write_line("HB:1")
    got, ignored = hwcheck.collect(link, 1, 0.5, FAST, inputs)
    assert got == ["HB:1"]
    assert ignored > 0


def test_an_extra_reply_fails(link):
    (scenario,) = parse_scenarios("=== x\n> HB:3\n< HB:3\n")
    link.extra = ["LOG:surprise"]
    result = hwcheck.run_scenario(link, scenario, set(), FAST)
    assert result.status == "FAIL"
    assert "LOG:surprise" in result.errors[0]


def test_a_missing_reply_fails(link):
    (scenario,) = parse_scenarios("=== x\n> HB:3\n< HB:3\n< HB:4\n")
    result = hwcheck.run_scenario(link, scenario, set(), FAST)
    assert result.status == "FAIL"


def test_input_cards_and_loosening():
    scenarios = load_scenarios()
    assert hwcheck.input_card_ids(scenarios) == {"A1", "D1", "T1"}
    assert hwcheck.loosen("CARD:A1,ANALOG_IN,0,0,1023,Light sensor") == (
        "CARD:A1,ANALOG_IN,{any},0,1023,Light sensor"
    )
    assert hwcheck.loosen("CARD:M1,MOTOR,0,-255,255,Left wheel") == (
        "CARD:M1,MOTOR,0,-255,255,Left wheel"
    )
    assert hwcheck.is_noise("VAL:A1:512", {"A1"})
    assert not hwcheck.is_noise("VAL:M1:0", {"A1"})
    assert not hwcheck.is_noise("ACK:A1", {"A1"})
