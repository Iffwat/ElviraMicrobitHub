"""USB serial transport: the micro:bit's COM port at 115200 baud.

pyserial is used with one reader thread and one writer thread instead of
pyserial-asyncio: that package polls on Windows, is barely maintained and does
not play well with qasync's event loop. Threads work on every loop and the
traffic is tiny (a few short lines per second, 20 Hz sensor updates at most).

* The reader thread hands received bytes to the asyncio loop with
  ``call_soon_threadsafe``; :class:`LineBuffer` turns them into lines there.
* Writes go through a single-thread executor, so lines never interleave and
  a stalled port never blocks the GUI.
* An unplugged cable makes ``read`` fail; that is reported once through
  ``_emit_disconnect()``. A deliberate ``disconnect()`` is not reported.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from .base import LineBuffer, Transport

BAUDRATE = 115200
#: USB vendor ID of the micro:bit's DAPLink interface chip.
MICROBIT_VID = 0x0D28

SerialFactory = Callable[[str, int], Any]


@dataclass(frozen=True)
class SerialPortInfo:
    device: str  # e.g. "COM5" or "/dev/ttyACM0"
    description: str
    serial_number: str | None = None

    @property
    def label(self) -> str:
        return f"{self.device}  micro:bit"


def list_microbits() -> list[SerialPortInfo]:
    """Serial ports that belong to a micro:bit (USB VID 0x0D28), sorted by name."""
    from serial.tools import list_ports

    found = [
        SerialPortInfo(p.device, p.description or "", p.serial_number)
        for p in list_ports.comports()
        if p.vid == MICROBIT_VID
    ]
    return sorted(found, key=lambda p: p.device)


def _open_serial(port: str, baudrate: int) -> Any:
    import serial

    # timeout: the reader wakes up 10x per second to notice disconnect();
    # write_timeout: a stalled port fails instead of hanging the writer.
    return serial.Serial(port, baudrate, timeout=0.1, write_timeout=1.0)


def _friendly_open_error(port: str, exc: Exception) -> str:
    text = str(exc)
    if "PermissionError" in text or "Access is denied" in text or "busy" in text.lower():
        return (
            f"{port} is in use by another program "
            "(close MakeCode, serial monitors or another MicrobitHub)"
        )
    if "FileNotFoundError" in text or "could not open port" in text:
        return f"{port} is not available (was the micro:bit unplugged?)"
    return f"cannot open {port}: {text}"


class SerialTransport(Transport):
    """Line link to a micro:bit over USB serial.

    Args:
        port: serial port name. None picks the first micro:bit found.
        baudrate: must match the firmware (115200).
        serial_factory: ``(port, baudrate) -> serial object``; tests pass a fake.
    """

    def __init__(
        self,
        port: str | None = None,
        *,
        baudrate: int = BAUDRATE,
        serial_factory: SerialFactory | None = None,
    ) -> None:
        super().__init__()
        self.port = port
        self.baudrate = baudrate
        self._factory = serial_factory or _open_serial
        self._serial: Any = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._reader: threading.Thread | None = None
        self._writer: ThreadPoolExecutor | None = None
        self._closing = threading.Event()
        self._buffer = LineBuffer()
        #: The port actually opened (useful when ``port`` was None).
        self.device: str | None = None

    # ---------------------------------------------------------------- Transport

    @property
    def is_connected(self) -> bool:
        return self._serial is not None

    async def connect(self) -> None:
        if self._serial is not None:
            return
        loop = asyncio.get_running_loop()
        port = self.port
        if port is None:
            found = await loop.run_in_executor(None, list_microbits)
            if not found:
                raise ConnectionError(
                    "no micro:bit found on USB (plug it in, or check the cable carries data)"
                )
            port = found[0].device
        try:
            ser = await loop.run_in_executor(None, self._factory, port, self.baudrate)
        except Exception as exc:  # noqa: BLE001 - pyserial raises several types
            raise ConnectionError(_friendly_open_error(port, exc)) from exc
        try:
            ser.reset_input_buffer()  # drop anything left from before we connected
        except Exception:  # noqa: BLE001 - not fatal
            pass

        self._loop = loop
        self._serial = ser
        self.device = port
        self._buffer.clear()
        self._closing.clear()
        self._writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="serial-tx")
        self._reader = threading.Thread(
            target=self._read_loop, args=(ser, loop), name="serial-rx", daemon=True
        )
        self._reader.start()

    async def disconnect(self) -> None:
        ser = self._serial
        if ser is None:
            return
        self._closing.set()
        self._serial = None
        try:
            ser.cancel_read()
        except Exception:  # noqa: BLE001 - not every backend supports it
            pass
        loop = asyncio.get_running_loop()
        reader, writer = self._reader, self._writer
        self._reader = self._writer = None
        if reader is not None:
            await loop.run_in_executor(None, reader.join, 1.0)
        if writer is not None:
            writer.shutdown(wait=False)
        await loop.run_in_executor(None, _close_quietly, ser)

    async def send_line(self, line: str) -> None:
        ser, writer = self._serial, self._writer
        if ser is None or writer is None:
            raise ConnectionError("serial port is not open")
        data = (line + "\n").encode("utf-8")
        loop = asyncio.get_running_loop()
        try:
            await loop.run_in_executor(writer, ser.write, data)
        except Exception as exc:  # noqa: BLE001 - unplugged, write timeout ...
            if self._serial is ser:
                self._lost(ser)
            raise ConnectionError(f"write to {self.device} failed: {exc}") from exc

    # ---------------------------------------------------------------- internals

    def _read_loop(self, ser: Any, loop: asyncio.AbstractEventLoop) -> None:
        while not self._closing.is_set():
            try:
                data = ser.read(ser.in_waiting or 1)
            except Exception:  # noqa: BLE001 - SerialException, OSError on unplug
                if not self._closing.is_set():
                    _call_soon(loop, self._lost, ser)
                return
            if data and not self._closing.is_set():
                _call_soon(loop, self._on_data, ser, data)

    def _on_data(self, ser: Any, data: bytes) -> None:
        if self._serial is not ser:  # disconnected meanwhile
            return
        for line in self._buffer.feed(data):
            self._emit_line(line)

    def _lost(self, ser: Any) -> None:
        """The port failed (cable unplugged): clean up and report it once."""
        if self._serial is not ser:
            return
        self._closing.set()
        self._serial = None
        if self._writer is not None:
            self._writer.shutdown(wait=False)
        self._reader = self._writer = None
        threading.Thread(target=_close_quietly, args=(ser,), daemon=True).start()
        self._emit_disconnect()


def _close_quietly(ser: Any) -> None:
    try:
        ser.close()
    except Exception:  # noqa: BLE001 - already gone
        pass


def _call_soon(loop: asyncio.AbstractEventLoop, fn: Callable[..., None], *args: Any) -> None:
    try:
        loop.call_soon_threadsafe(fn, *args)
    except RuntimeError:  # loop closed: nobody is listening any more
        pass
