"""Fake bleak client backed by a SimTransport (shared by the Bluetooth tests).

It behaves like ``bleak.BleakClient`` as far as BleTransport uses it, with the
micro:bit's characteristic layout by default (writes on ...0003, indications
from ...0002: the reverse of Nordic's naming) or Nordic's standard one.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

from microbithub.transport.base import LineBuffer
from microbithub.transport.ble import UART_SERVICE
from microbithub.transport.sim import SimTransport

MICROBIT_LAYOUT = {
    "6e400003-b5a3-f393-e0a9-e50e24dcca9e": ["write", "write-without-response"],
    "6e400002-b5a3-f393-e0a9-e50e24dcca9e": ["indicate"],
}
NORDIC_LAYOUT = {
    "6e400002-b5a3-f393-e0a9-e50e24dcca9e": ["write", "write-without-response"],
    "6e400003-b5a3-f393-e0a9-e50e24dcca9e": ["notify"],
}


@dataclass
class FakeChar:
    uuid: str
    properties: list[str]


@dataclass
class FakeService:
    uuid: str
    characteristics: list[FakeChar] = field(default_factory=list)


class FakeServices:
    def __init__(self, services: list[FakeService]) -> None:
        self._services = {s.uuid: s for s in services}

    def get_service(self, uuid: str) -> FakeService | None:
        return self._services.get(uuid)


class FakeBleakClient:
    """One BLE connection to a simulated micro:bit."""

    def __init__(
        self,
        address,
        *,
        disconnected_callback=None,
        timeout=None,
        services=None,
        winrt=None,
        layout=None,
        has_uart=True,
        connect_error: Exception | None = None,
        sim_options: dict | None = None,
    ) -> None:
        self.address = address
        self.kwargs = {"timeout": timeout, "services": services, "winrt": winrt}
        self._disconnected_callback = disconnected_callback
        chars = [FakeChar(u, p) for u, p in (layout or MICROBIT_LAYOUT).items()]
        self.services = FakeServices([FakeService(UART_SERVICE, chars)] if has_uart else [])
        self.connect_error = connect_error
        self.sim = SimTransport(animate=False, **(sim_options or {}))
        self.sim.set_handlers(self._from_sim)
        self.is_connected = False
        self.calls: list[str] = []
        self.writes: list[bytes] = []
        self.write_times: list[float] = []
        self._notify = None
        self._rx = LineBuffer()

    async def connect(self) -> None:
        self.calls.append("connect")
        if self.connect_error is not None:
            raise self.connect_error
        await self.sim.connect()
        self.is_connected = True

    async def disconnect(self) -> None:
        self.calls.append("disconnect")
        if self.is_connected:
            self.is_connected = False
            await self.sim.disconnect()

    async def start_notify(self, char, callback) -> None:
        assert {"notify", "indicate"} & set(char.properties), "subscribed to a non-notify char"
        self.calls.append("start_notify")
        self._notify = (char, callback)

    async def stop_notify(self, char) -> None:
        self.calls.append("stop_notify")
        self._notify = None

    async def write_gatt_char(self, char, data, response=None) -> None:
        if not self.is_connected:
            raise OSError("not connected")
        assert {"write", "write-without-response"} & set(char.properties), "wrote to a read char"
        assert len(data) <= 20, f"BLE write of {len(data)} bytes"
        data.decode("utf-8")  # raises if a UTF-8 character was split
        self.writes.append(bytes(data))
        self.write_times.append(asyncio.get_running_loop().time())
        await asyncio.sleep(0.002)  # an acknowledged write takes a connection event
        for line in self._rx.feed(bytes(data)):
            await self.sim.send_line(line)

    # -- simulated micro:bit -> PC ------------------------------------------

    def _from_sim(self, line: str) -> None:
        if self._notify is None:
            return
        char, callback = self._notify
        data = (line + "\n").encode("utf-8")
        for i in range(0, len(data), 20):  # indications carry 20 bytes at most
            callback(char, bytearray(data[i : i + 20]))

    # -- test helpers ------------------------------------------------------------

    def drop(self) -> None:
        """The radio link is lost (robot switched off, out of range)."""
        self.is_connected = False
        self.sim.simulate_disconnect()
        if self._disconnected_callback is not None:
            self._disconnected_callback(self)

    def sent_lines(self) -> list[str]:
        return b"".join(self.writes).decode("utf-8").splitlines()
