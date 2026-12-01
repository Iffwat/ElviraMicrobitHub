"""BleTransport against a simulated micro:bit behind a fake bleak client."""

from __future__ import annotations

import asyncio

import pytest

from ble_fakes import NORDIC_LAYOUT, FakeBleakClient
from microbithub.core.session import DeviceSession, SessionState
from microbithub.transport import ble as ble_mod
from microbithub.transport.ble import BleDeviceInfo, BleTransport, utf8_chunks


def make(**client_options):
    clients: list[FakeBleakClient] = []

    def factory(address, **kwargs):
        client = FakeBleakClient(address, **kwargs, **client_options)
        clients.append(client)
        return client

    return BleTransport("D1:AC:67:A7:51:48", client_factory=factory), clients


async def wait_until(cond, timeout=2.0):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not cond():
        if loop.time() > end:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.01)


@pytest.mark.parametrize("layout", [None, NORDIC_LAYOUT], ids=["microbit-layout", "nordic-layout"])
async def test_session_over_ble(layout):
    transport, clients = make(layout=layout)
    session = DeviceSession(transport, heartbeat_interval=0.05)
    await session.connect()
    try:
        client = clients[0]
        assert client.kwargs["services"] == [ble_mod.UART_SERVICE]
        assert client.kwargs["winrt"] == {"use_cached_services": False}
        assert len(session.cards) == 9
        assert await session.set_value("M1", 150)
        assert client.sim.cards["M1"].value == 150
        assert await session.set_value("T2", "Grüße, robot ✓")  # escaped + UTF-8
        await wait_until(lambda: client.sim.cards["T2"].value == "Grüße, robot ✓")
        await wait_until(lambda: session.latency_ms is not None)
    finally:
        await session.disconnect()


async def test_unsubscribes_before_disconnecting():
    # Without stop_notify, Windows keeps the link up for minutes and the
    # micro:bit stops advertising (measured on hardware).
    transport, clients = make()
    await transport.connect()
    await transport.disconnect()
    calls = clients[0].calls
    assert calls.index("stop_notify") < calls.index("disconnect")
    assert not transport.is_connected
    await transport.disconnect()  # twice is fine


def test_utf8_chunks_never_split_a_character():
    data = ("SET:T2:" + "é✓" * 10 + "\n").encode()
    chunks = utf8_chunks(data)
    assert b"".join(chunks) == data
    assert all(len(c) <= 20 for c in chunks)
    for c in chunks:
        c.decode("utf-8")
    assert utf8_chunks(b"") == []
    assert utf8_chunks(b"HB:1\n") == [b"HB:1\n"]


async def test_short_lines_are_packed_into_one_write():
    transport, clients = make()
    await transport.connect()
    try:
        await transport.send_line("HB:1")
        await transport.send_line("SET:D2:1")
        await wait_until(lambda: len(clients[0].sent_lines()) == 2)
        assert clients[0].writes[0] == b"HB:1\nSET:D2:1\n"  # 14 bytes, one write
    finally:
        await transport.disconnect()


async def test_a_newer_set_replaces_an_unsent_one():
    transport, clients = make()
    session = DeviceSession(transport, heartbeat_interval=0)
    await session.connect()
    try:
        for v in range(0, 200, 4):  # a slider drag: 50 values at once
            await session.set_value("M1", v, wait_ack=False)
        assert await session.set_value("M1", 123)  # the release, with ACK
        assert clients[0].sim.cards["M1"].value == 123
        sent = [ln for ln in clients[0].sent_lines() if ln.startswith("SET:M1")]
        assert len(sent) < 10  # most of the 51 values never had to be sent
        assert transport.coalesced > 40
    finally:
        await session.disconnect()


async def test_heartbeats_go_first():
    transport, clients = make()
    await transport.connect()
    try:
        transport.line_interval = 0.05  # slow, so a queue builds up
        for card in ("M1", "M2", "S1", "D2"):
            await transport.send_line(f"SET:{card}:10")
        await transport.send_line("HB:1")
        await transport.send_line("HB:2")  # replaces the unsent HB:1
        await wait_until(lambda: len(clients[0].sent_lines()) >= 5, timeout=3)
        lines = clients[0].sent_lines()
        assert "HB:1" not in lines
        assert lines.index("HB:2") <= 1  # right after the first packet at most
    finally:
        await transport.disconnect()


async def test_rate_limit():
    transport, clients = make()
    await transport.connect()
    try:
        transport.line_interval = 0.02  # 50 lines/s for a quick test
        for n in range(20):
            await transport.send_line(f"LOG:x{n:02}")  # not coalesced
        await wait_until(lambda: len(clients[0].sent_lines()) == 20, timeout=3)
        times = clients[0].write_times
        # 20 lines, at most 2 per 20-byte write: >= 10 writes, ~0.38 s minimum.
        assert times[-1] - times[0] >= 0.3
    finally:
        await transport.disconnect()


async def test_radio_loss_is_reported_once():
    transport, clients = make()
    session = DeviceSession(transport, heartbeat_interval=0.05)
    errors = []
    session.error.connect(errors.append)
    await session.connect()
    clients[0].drop()
    await wait_until(lambda: session.state is SessionState.DISCONNECTED)
    await asyncio.sleep(0.15)
    assert errors.count("Connection lost") == 1
    assert not transport.is_connected
    with pytest.raises(ConnectionError):
        await transport.send_line("HB:1")


async def test_reconnect_with_the_same_transport():
    transport, clients = make()
    for _ in range(2):
        session = DeviceSession(transport, heartbeat_interval=0)
        await session.connect()
        await session.disconnect()
    assert len(clients) == 2


async def test_not_found_gives_a_clear_error():
    class BleakDeviceNotFoundError(Exception):
        pass

    transport, _ = make(
        connect_error=BleakDeviceNotFoundError("Device with address X was not found.")
    )
    with pytest.raises(ConnectionError, match="not found over Bluetooth"):
        await transport.connect()


async def test_timeout_gives_a_clear_error():
    transport, _ = make(connect_error=TimeoutError())
    with pytest.raises(ConnectionError, match="timed out"):
        await transport.connect()


async def test_device_without_uart_service():
    transport, clients = make(has_uart=False)
    with pytest.raises(ConnectionError, match="no Bluetooth UART service"):
        await transport.connect()
    assert clients[0].calls[-1] == "disconnect"
    assert not transport.is_connected


async def test_scan_keeps_only_microbits(monkeypatch):
    class Dev:
        def __init__(self, address, name):
            self.address, self.name = address, name

    class Adv:
        def __init__(self, name, rssi):
            self.local_name, self.rssi = name, rssi

    async def discover(timeout, return_adv):
        assert return_adv
        return {
            "a": (Dev("AA", None), Adv("BBC micro:bit [zituz]", -60)),
            "b": (Dev("BB", "Headphones"), Adv("Headphones", -40)),
            "c": (Dev("CC", None), Adv("BBC micro:bit [gopov]", -45)),
            "d": (Dev("DD", None), Adv(None, -30)),
        }

    import bleak

    monkeypatch.setattr(bleak.BleakScanner, "discover", staticmethod(discover))
    found = await ble_mod.scan_microbits(0.1)
    assert [d.address for d in found] == ["CC", "AA"]  # strongest first
    assert found[0].label == "micro:bit [gopov]  (-45 dBm)"


def test_device_info_names():
    info = BleDeviceInfo("AA", "BBC micro:bit [zituz]", -47)
    assert info.short_name == "zituz"
    assert BleDeviceInfo("AA", "odd name").label == "micro:bit [odd name]"


async def test_heartbeats_cannot_starve_other_lines():
    transport, clients = make()
    await transport.connect()
    try:
        transport.line_interval = 0.03

        async def flood():
            for n in range(40):  # one heartbeat per send slot: the worst case
                await transport.send_line(f"HB:{n}")
                await asyncio.sleep(0.03)

        task = asyncio.create_task(flood())
        await transport.send_line("SET:T2:a long text that never fits with a heartbeat")
        await wait_until(
            lambda: any(ln.startswith("SET:T2") for ln in clients[0].sent_lines()), 1.0
        )
        task.cancel()
    finally:
        await transport.disconnect()
