"""Fake pyserial port backed by a SimTransport (shared by the serial tests)."""

from __future__ import annotations

import asyncio
import threading

from microbithub.transport.sim import SimTransport


class FakeSerial:
    """A pyserial-like port wired to a SimTransport running in a thread."""

    def __init__(self, *, chunk: int = 4096, sim_options: dict | None = None) -> None:
        self.chunk = chunk
        self.closed = False
        self.unplugged = False
        self.written = bytearray()
        self._rx = bytearray()
        self._cond = threading.Condition()
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()
        self.sim = SimTransport(animate=False, **(sim_options or {}))
        self.sim.set_handlers(self._from_sim)
        self._run(self.sim.connect())
        self._tx = b""

    def _run(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout=5)

    def _from_sim(self, line: str) -> None:
        with self._cond:
            self._rx += (line + "\n").encode("utf-8")
            self._cond.notify_all()

    # pyserial API --------------------------------------------------------

    @property
    def in_waiting(self) -> int:
        self._check()
        return len(self._rx)

    def read(self, size: int = 1) -> bytes:
        with self._cond:
            if not self._rx:
                self._cond.wait(timeout=0.1)
            self._check()
            n = min(size, self.chunk, len(self._rx))
            data = bytes(self._rx[:n])
            del self._rx[:n]
            return data

    def write(self, data: bytes) -> int:
        self._check()
        self.written += data
        self._tx += data
        while b"\n" in self._tx:
            line, self._tx = self._tx.split(b"\n", 1)
            self._run(self.sim.send_line(line.decode("utf-8")))
        return len(data)

    def reset_input_buffer(self) -> None:
        with self._cond:
            self._rx.clear()

    def cancel_read(self) -> None:
        with self._cond:
            self._cond.notify_all()

    def close(self) -> None:
        self.closed = True
        self.cancel_read()

    # test helpers --------------------------------------------------------

    def unplug(self) -> None:
        with self._cond:
            self.unplugged = True
            self._cond.notify_all()

    def inject(self, data: bytes) -> None:
        with self._cond:
            self._rx += data
            self._cond.notify_all()

    def _check(self) -> None:
        if self.unplugged or self.closed:
            raise OSError("ClearCommError failed (device unplugged)")

    def shutdown(self) -> None:
        self._run(self.sim.disconnect())
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=5)
