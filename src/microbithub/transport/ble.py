"""Bluetooth (BLE) transport: the micro:bit's UART service, via bleak.

Everything here was shaped by measurements on a micro:bit V2 + Windows 11
(see docs/phases/phase-5-bluetooth.md):

* **Characteristics are picked by property**, not UUID. The micro:bit swaps
  Nordic's UUIDs (it writes on ...0002 with *indications* and reads on
  ...0003); picking "the one we can write" / "the one that notifies" works
  for both layouts.
* **Writes are acknowledged** (``response=True``), at most 20 bytes, never
  splitting a UTF-8 character. One write takes about one connection event,
  which caps the link at ~30 writes/s, so:
* **The real ceiling is the micro:bit's replies**: it answers every command
  (``ACK``) and can send only ~30 lines/s over BLE. Above that its handler
  blocks, its 61-byte receive buffer overflows (corrupted lines) and
  heartbeats are delayed until the watchdog trips. So the send queue:
  - sends at most ``max_lines_per_second`` lines (default 20),
  - lets a newer ``SET`` for a card **replace** an unsent older one, so the
    card still ends at the latest value (only the latest slider position
    matters),
  - puts heartbeats **first** (a newer one replaces an unsent older one),
  - packs only what fits in one 20-byte write.
* **Unsubscribe before disconnecting.** Otherwise Windows keeps the link up
  for minutes and the micro:bit doesn't advertise, so it can't be found again.
* **No GATT cache, UART service only**: after the micro:bit is reflashed or
  reset, a cached service table makes discovery fail on Windows.
* The connection asks Windows for throughput-optimized parameters (best
  effort); its 2 s link timeout also notices a lost robot sooner.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .base import LineBuffer, Transport

log = logging.getLogger(__name__)

UART_SERVICE = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
#: The micro:bit advertises as "BBC micro:bit [zituz]".
NAME_PREFIX = "BBC micro:bit"
#: Bytes per write (the default ATT MTU of 23 minus 3).
CHUNK = 20
#: Lines per second the micro:bit can answer reliably over BLE (measured ~30).
MAX_LINES_PER_SECOND = 20.0

ClientFactory = Callable[..., Any]


@dataclass(frozen=True)
class BleDeviceInfo:
    address: str
    name: str
    rssi: int | None = None

    @property
    def short_name(self) -> str:
        """``zituz`` from ``BBC micro:bit [zituz]``."""
        name = self.name
        if "[" in name and name.endswith("]"):
            return name[name.index("[") + 1 : -1]
        return name

    @property
    def label(self) -> str:
        signal = f"  ({self.rssi} dBm)" if self.rssi is not None else ""
        return f"micro:bit [{self.short_name}]{signal}"


async def scan_microbits(timeout: float = 4.0) -> list[BleDeviceInfo]:
    """micro:bits advertising nearby, strongest signal first."""
    from bleak import BleakScanner

    found = await BleakScanner.discover(timeout=timeout, return_adv=True)
    result = []
    for device, adv in found.values():
        name = adv.local_name or device.name or ""
        if name.startswith(NAME_PREFIX):
            result.append(BleDeviceInfo(device.address, name, adv.rssi))
    return sorted(result, key=lambda d: -(d.rssi if d.rssi is not None else -999))


def utf8_chunks(data: bytes, size: int = CHUNK) -> list[bytes]:
    """Split ``data`` into pieces of at most ``size`` bytes, never inside a UTF-8 character."""
    chunks = []
    start = 0
    while start < len(data):
        end = min(start + size, len(data))
        if end < len(data):
            # Step back while the next byte is a continuation byte (10xxxxxx).
            while end > start and (data[end] & 0xC0) == 0x80:
                end -= 1
            if end == start:  # cannot happen with valid UTF-8 and size >= 4
                end = start + size
        chunks.append(data[start:end])
        start = end
    return chunks


def _coalesce_key(line: str) -> str | None:
    """Lines with the same key replace each other while unsent: one per card, one HB."""
    head = line[:4].upper()
    if head == "SET:":
        card_id, sep, _ = line[4:].partition(":")
        return "SET:" + card_id if sep else None
    if head[:3] == "HB:":
        return "HB"
    return None


def _default_client(device: Any, **kwargs: Any) -> Any:
    from bleak import BleakClient

    return BleakClient(device, **kwargs)


class BleTransport(Transport):
    """Line link to a micro:bit over Bluetooth LE (Nordic UART service).

    Args:
        address: the micro:bit's Bluetooth address (from :func:`scan_microbits`).
        connect_timeout: seconds for the BLE connection and service discovery.
        max_lines_per_second: send rate limit (see the module notes).
        client_factory: ``(address, **kwargs) -> BleakClient``; tests pass a fake.
    """

    def __init__(
        self,
        address: str,
        *,
        connect_timeout: float = 15.0,
        max_lines_per_second: float = MAX_LINES_PER_SECOND,
        client_factory: ClientFactory | None = None,
    ) -> None:
        super().__init__()
        self.address = address
        self.connect_timeout = connect_timeout
        self.line_interval = 1.0 / max_lines_per_second
        self._factory = client_factory or _default_client
        self._client: Any = None
        self._tx_char: Any = None
        self._rx_char: Any = None
        self._buffer = LineBuffer()
        self._queue: list[str] = []
        self._wakeup: asyncio.Event | None = None
        self._sender: asyncio.Task | None = None
        self._closing = False
        self._loop: asyncio.AbstractEventLoop | None = None
        #: Statistics, for tests and the docs.
        self.writes = 0
        self.coalesced = 0
        #: True when the last packet held only a heartbeat (see send_line).
        self._last_packet_hb_only = False

    # ---------------------------------------------------------------- Transport

    @property
    def is_connected(self) -> bool:
        return self._client is not None

    async def connect(self) -> None:
        if self._client is not None:
            return
        self._loop = asyncio.get_running_loop()
        self._closing = False
        client = self._factory(
            self.address,
            disconnected_callback=self._on_bleak_disconnect,
            timeout=self.connect_timeout,
            services=[UART_SERVICE],
            winrt={"use_cached_services": False},
        )
        try:
            await client.connect()
        except Exception as exc:  # noqa: BLE001 - bleak raises many types
            raise ConnectionError(_friendly_connect_error(exc)) from exc
        try:
            service = client.services.get_service(UART_SERVICE)
            if service is None:
                raise ConnectionError(
                    "this micro:bit has no Bluetooth UART service (flash the MicrobitHub firmware)"
                )
            tx = rx = None
            for ch in service.characteristics:
                props = set(ch.properties)
                if tx is None and props & {"write", "write-without-response"}:
                    tx = ch
                elif rx is None and props & {"notify", "indicate"}:
                    rx = ch
            if tx is None or rx is None:
                raise ConnectionError("Bluetooth UART service is incomplete")
            self._tx_char, self._rx_char = tx, rx
            self._buffer.clear()
            await client.start_notify(rx, self._on_notify)
        except BaseException:
            await _disconnect_quietly(client)
            raise
        self._client = client
        self._request_fast_connection(client)
        self._queue.clear()
        self._wakeup = asyncio.Event()
        self._sender = asyncio.create_task(self._send_loop(), name="ble-tx")

    async def disconnect(self) -> None:
        client = self._client
        if client is None:
            return
        self._closing = True
        self._client = None
        await self._stop_sender()
        try:
            # Without this, Windows keeps the link up for minutes after the
            # disconnect and the micro:bit stops advertising.
            await client.stop_notify(self._rx_char)
        except Exception:  # noqa: BLE001 - link may already be gone
            pass
        await _disconnect_quietly(client)

    async def send_line(self, line: str) -> None:
        if self._client is None or self._wakeup is None:
            raise ConnectionError("Bluetooth is not connected")
        key = _coalesce_key(line)
        if key is not None:
            for i, queued in enumerate(self._queue):
                if _coalesce_key(queued) == key:
                    self._queue[i] = line  # the newer one replaces the unsent one
                    self.coalesced += 1
                    self._wakeup.set()
                    return
        if key == "HB" and not self._last_packet_hb_only:
            # First in line so the watchdog never starves, but never twice in a
            # row: heartbeats alone must not starve the other lines either.
            self._queue.insert(0, line)
        else:
            self._queue.append(line)
        self._wakeup.set()

    # ---------------------------------------------------------------- internals

    async def _send_loop(self) -> None:
        assert self._wakeup is not None
        loop = asyncio.get_running_loop()
        next_send = loop.time()
        while True:
            await self._wakeup.wait()
            self._wakeup.clear()
            while self._queue:
                delay = next_send - loop.time()
                if delay > 0:
                    await asyncio.sleep(delay)  # meanwhile new SETs coalesce
                client = self._client
                if client is None:
                    return
                # Pack lines while they fit one write; a long line goes alone.
                packet = bytearray()
                lines = 0
                only_hb = True
                while self._queue:
                    data = (self._queue[0] + "\n").encode("utf-8")
                    if packet and len(packet) + len(data) > CHUNK:
                        break
                    packet += data
                    lines += 1
                    only_hb = only_hb and _coalesce_key(self._queue.pop(0)) == "HB"
                self._last_packet_hb_only = only_hb
                now = loop.time()
                next_send = max(next_send, now) + lines * self.line_interval
                try:
                    for chunk in utf8_chunks(bytes(packet)):
                        await client.write_gatt_char(self._tx_char, chunk, response=True)
                        self.writes += 1
                except Exception as exc:  # noqa: BLE001 - link lost mid-write
                    log.debug("BLE write failed: %s", exc)
                    if self._client is client and not self._closing:
                        self._lost()
                    return

    async def _stop_sender(self) -> None:
        sender, self._sender = self._sender, None
        if sender is not None and sender is not asyncio.current_task():
            sender.cancel()
            await asyncio.gather(sender, return_exceptions=True)

    def _on_notify(self, _char: Any, data: bytearray) -> None:
        for line in self._buffer.feed(bytes(data)):
            self._emit_line(line)

    def _on_bleak_disconnect(self, client: Any) -> None:
        loop = self._loop
        if loop is None:
            return
        try:
            loop.call_soon_threadsafe(self._lost_if_current, client)
        except RuntimeError:  # loop closed
            pass

    def _lost_if_current(self, client: Any) -> None:
        if self._client is client and not self._closing:
            self._lost()

    def _lost(self) -> None:
        """The radio link dropped: clean up and report it once."""
        client, self._client = self._client, None
        self._closing = True
        sender, self._sender = self._sender, None
        if sender is not None and sender is not asyncio.current_task():
            sender.cancel()
        if client is not None:
            asyncio.ensure_future(_disconnect_quietly(client))
        self._emit_disconnect()

    @staticmethod
    def _request_fast_connection(client: Any) -> None:
        """Ask Windows for throughput-optimized connection parameters (best effort)."""
        try:
            from winrt.windows.devices.bluetooth import (
                BluetoothLEPreferredConnectionParameters as Params,
            )

            device = client._backend._requester  # noqa: SLF001 - no public API in bleak
            device.request_preferred_connection_parameters(Params.throughput_optimized)
        except Exception as exc:  # noqa: BLE001 - other OS, older Windows, fake client
            log.debug("connection parameters not changed: %s", exc)


async def _disconnect_quietly(client: Any) -> None:
    try:
        await client.disconnect()
    except Exception:  # noqa: BLE001 - already gone
        pass


def _friendly_connect_error(exc: Exception) -> str:
    text = str(exc) or type(exc).__name__
    if "not found" in text.lower():
        return (
            "micro:bit not found over Bluetooth (is it switched on and nearby? "
            "Scan again; it can take a few seconds after a disconnect)"
        )
    if isinstance(exc, TimeoutError) or "timeout" in text.lower():
        return "Bluetooth connection timed out (move closer, or press ⟳ and try again)"
    return f"Bluetooth connection failed: {text}"
