"""SerialTransport, end to end against the simulator through a fake serial port.

FakeSerial behaves like a pyserial ``Serial`` (blocking ``read`` with a
timeout, ``in_waiting``, ``write``, ``cancel_read``, ``close``). Behind it,
a SimTransport runs in its own event loop thread and answers like a real
micro:bit, so the whole stack (reader thread, writer thread, LineBuffer,
DeviceSession) is exercised without hardware.
"""

from __future__ import annotations

import asyncio

import pytest

from microbithub.core.session import DeviceSession, SessionState
from microbithub.transport import serial as serial_mod
from microbithub.transport.serial import SerialPortInfo, SerialTransport, list_microbits
from serial_fakes import FakeSerial


@pytest.fixture
def fake():
    port = FakeSerial()
    yield port
    port.shutdown()


def transport_for(port: FakeSerial, name: str = "COM9") -> SerialTransport:
    opened = []

    def factory(device, baudrate):
        opened.append((device, baudrate))
        return port

    t = SerialTransport(name, serial_factory=factory)
    t.opened = opened  # type: ignore[attr-defined]
    return t


async def wait_until(cond, timeout=2.0):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not cond():
        if loop.time() > end:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.01)


async def test_session_over_serial(fake):
    transport = transport_for(fake)
    session = DeviceSession(transport, heartbeat_interval=0.05)
    await session.connect()
    try:
        assert transport.opened == [("COM9", 115200)]
        assert transport.device == "COM9"
        assert session.device_info.name == "MicrobitHub-Sim"
        assert set(session.cards) == {"M1", "M2", "S1", "A1", "D1", "D2", "T1", "T2", "B1"}
        assert await session.set_value("M1", 120)
        assert fake.sim.cards["M1"].value == 120
        assert await session.set_value("S1", 0)  # clamped by the device
        assert session.cards["S1"].value == 20
        await session.estop()
        await wait_until(lambda: session.estopped)
        assert fake.sim.cards["M1"].value == 0
        await wait_until(lambda: session.latency_ms is not None)  # heartbeats echo
    finally:
        await session.disconnect()
    assert fake.closed
    assert not transport.is_connected


async def test_lines_split_into_tiny_chunks():
    port = FakeSerial(chunk=3)  # every read returns at most 3 bytes
    try:
        session = DeviceSession(transport_for(port), heartbeat_interval=0)
        await session.connect()
        assert len(session.cards) == 9
        assert session.cards["T1"].label == "Status"
        await session.disconnect()
    finally:
        port.shutdown()


async def test_utf8_split_across_reads(fake):
    transport = transport_for(fake)
    lines = []
    transport.set_handlers(lines.append)
    await transport.connect()
    try:
        data = "LOG:café ✓\n".encode()
        for i in range(len(data)):  # one byte at a time, through multi-byte chars
            fake.inject(data[i : i + 1])
        await wait_until(lambda: lines)
        assert lines == ["LOG:café ✓"]
    finally:
        await transport.disconnect()


async def test_unplug_is_reported_once(fake):
    transport = transport_for(fake)
    session = DeviceSession(transport, heartbeat_interval=0.05)
    errors, lost = [], []
    session.error.connect(errors.append)
    original = transport._disconnect_handler

    def counting():
        lost.append(1)
        original()

    transport._disconnect_handler = counting
    await session.connect()
    fake.unplug()
    await wait_until(lambda: session.state is SessionState.DISCONNECTED)
    await asyncio.sleep(0.2)  # heartbeat writes after the unplug must not report again
    assert lost == [1]
    assert "Connection lost" in errors
    assert not transport.is_connected
    with pytest.raises(ConnectionError):
        await transport.send_line("HB:1")


async def test_deliberate_disconnect_is_not_reported(fake):
    transport = transport_for(fake)
    lost = []
    transport.set_handlers(lambda line: None, lambda: lost.append(1))
    await transport.connect()
    await transport.disconnect()
    await transport.disconnect()  # twice is fine
    await asyncio.sleep(0.15)
    assert lost == []
    assert fake.closed


async def test_reconnect_after_disconnect():
    ports = [FakeSerial(), FakeSerial()]
    try:
        it = iter(ports)
        transport = SerialTransport("COM9", serial_factory=lambda d, b: next(it))
        for _ in range(2):
            session = DeviceSession(transport, heartbeat_interval=0)
            await session.connect()
            assert session.is_ready
            await session.disconnect()
        assert all(p.closed for p in ports)
    finally:
        for p in ports:
            p.shutdown()


async def test_port_in_use_gives_a_clear_error():
    def busy(device, baudrate):
        raise OSError("could not open port 'COM9': PermissionError(13, 'Access is denied.')")

    with pytest.raises(ConnectionError, match="in use by another program"):
        await SerialTransport("COM9", serial_factory=busy).connect()


async def test_no_microbit_found(monkeypatch):
    monkeypatch.setattr(serial_mod, "list_microbits", lambda: [])
    with pytest.raises(ConnectionError, match="no micro:bit found"):
        await SerialTransport(None, serial_factory=lambda d, b: None).connect()


async def test_auto_picks_first_microbit(monkeypatch, fake):
    monkeypatch.setattr(
        serial_mod,
        "list_microbits",
        lambda: [SerialPortInfo("COM4", "mbed"), SerialPortInfo("COM7", "mbed")],
    )
    transport = SerialTransport(None, serial_factory=lambda d, b: fake)
    await transport.connect()
    assert transport.device == "COM4"
    await transport.disconnect()


async def test_send_requires_connection():
    with pytest.raises(ConnectionError):
        await SerialTransport("COM9").send_line("HB:1")


def test_list_microbits_filters_by_vendor(monkeypatch):
    class Port:
        def __init__(self, device, vid, serial_number=None):
            self.device, self.vid, self.description = device, vid, "USB Serial Device"
            self.serial_number = serial_number

    from serial.tools import list_ports

    monkeypatch.setattr(
        list_ports,
        "comports",
        lambda: [
            Port("COM3", None),
            Port("COM7", 0x0D28, "9906"),
            Port("COM5", 0x0D28),
            Port("COM6", 0x1234),
        ],
    )
    found = list_microbits()
    assert [p.device for p in found] == ["COM5", "COM7"]
    assert found[1].serial_number == "9906"
    assert found[0].label == "COM5  micro:bit"


async def test_already_estopped_device_shows_resume(fake):
    fake.sim.estopped = True  # left E-stopped by an earlier session
    session = DeviceSession(transport_for(fake), heartbeat_interval=0)
    events = []
    session.event_received.connect(events.append)
    await session.connect()
    try:
        assert not session.estopped  # nothing tells us yet
        assert not await session.set_value("M1", 100)
        assert session.estopped and events == ["ESTOP"]
        await session.resume()
        await wait_until(lambda: not session.estopped)
        assert await session.set_value("M1", 100)
    finally:
        await session.disconnect()


async def test_first_command_after_connect_beats_a_tripped_watchdog(fake):
    # An earlier session ended without a goodbye: the device's watchdog tripped
    # and refuses motor commands until it sees a heartbeat.
    fake.sim._last_hb = 0.0
    fake.sim._wd_tripped = True
    session = DeviceSession(transport_for(fake), heartbeat_interval=0.25)
    errors = []
    session.error.connect(errors.append)
    await session.connect()
    try:
        assert await session.set_value("M1", 100)  # sent right away, no NAK
        assert errors == []
    finally:
        await session.disconnect()
