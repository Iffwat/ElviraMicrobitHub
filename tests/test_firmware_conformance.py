"""Conformance scenarios (firmware/conformance/scenarios.txt) against SimTransport.

The same file is run against the MakeCode firmware logic by firmware/host
(Node). Both passing means the firmware answers like the simulator.
"""

from __future__ import annotations

import asyncio

import pytest

from microbithub.core.protocol import checksum
from microbithub.devtools.conformance import (
    Scenario,
    load_scenarios,
    matches,
    parse_scenarios,
)
from microbithub.transport.sim import SimTransport

#: Time the simulator gets to answer one line.
REPLY_WAIT = 0.03


async def run_scenario(scenario: Scenario) -> None:
    sim = SimTransport(animate=False)
    replies: list[str] = []
    sim.set_handlers(replies.append)
    await sim.connect()
    try:
        for i, step in enumerate(scenario.steps):
            if step.kind == ">":
                await sim.send_line(step.arg)
                await asyncio.sleep(REPLY_WAIT)
            elif step.kind == "!":
                card_id, _, value = step.arg.partition(" ")
                sim.set_sensor(card_id, value)
            elif step.kind == "~":
                await asyncio.sleep(int(step.arg) / 1000)
            got, replies[:] = list(replies), []
            where = f"{scenario.name!r} step {i + 1} ({step.kind} {step.arg})"
            assert len(got) == len(step.expected), f"{where}: got {got}, want {step.expected}"
            for want, line in zip(step.expected, got, strict=True):
                assert matches(want, line), f"{where}: got {line!r}, want {want!r}"
    finally:
        await sim.disconnect()


ALL = load_scenarios()


def test_scenario_file_is_not_empty():
    assert len(ALL) >= 10


@pytest.mark.parametrize("scenario", ALL, ids=[s.name for s in ALL])
async def test_simulator_conforms(scenario):
    await run_scenario(scenario)


def test_matching():
    assert matches("HELLO:2,{any}", "HELLO:2,MicrobitHub-Sim,sim-0.1.0")
    assert not matches("ACK:M1", "ACK:M10")
    assert matches("LOG:Rejected line: {any}", "LOG:Rejected line: x")


def test_parser_appends_checksum():
    (scenario,) = parse_scenarios("=== x\n>> SET:M1:5\n< ACK:M1\n")
    assert scenario.steps[0].arg == f"SET:M1:5*{checksum('SET:M1:5')}"
    assert scenario.steps[0].expected == ["ACK:M1"]
