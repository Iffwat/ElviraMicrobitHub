"""Plays back a recorded session (``.mhubrec``) as if it were a micro:bit.

It answers the handshake with the recorded device and cards, then sends the
recorded lines at their original times, so the whole dashboard (cards, charts,
terminal, CSV log) works on a replay exactly as on a live robot.

Values the PC sends are acknowledged and ignored: a replay cannot be changed.
(The window also locks the controls while replaying.)
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from ..core.logger import Recording, read_recording
from ..core.protocol import (
    PROTOCOL_VERSION,
    Ack,
    EStop,
    Event,
    Heartbeat,
    Hello,
    Log,
    Map,
    Message,
    Nak,
    ProtocolError,
    Resume,
    Set,
    Sync,
    Synced,
    decode,
    encode,
)
from .base import Transport


class ReplayTransport(Transport):
    """Args:
    source: a recording, or the path of a ``.mhubrec`` file (read on connect).
    speed: playback speed (2.0 = twice as fast).
    """

    def __init__(self, source: Recording | str | Path, *, speed: float = 1.0) -> None:
        super().__init__()
        if speed <= 0:
            raise ValueError("speed must be positive")
        self.source = source
        self.speed = speed
        self.recording: Recording | None = source if isinstance(source, Recording) else None
        self.finished = False
        self._connected = False
        self._play_task: asyncio.Task | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    @property
    def is_connected(self) -> bool:
        return self._connected

    async def connect(self) -> None:
        if self._connected:
            return
        if self.recording is None:
            # RecordingError (bad file) goes to the caller like any connect error.
            self.recording = read_recording(self.source)  # type: ignore[arg-type]
        self._loop = asyncio.get_running_loop()
        self.finished = False
        self._connected = True

    async def disconnect(self) -> None:
        self._connected = False
        task, self._play_task = self._play_task, None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def send_line(self, line: str) -> None:
        if not self._connected:
            raise ConnectionError("replay is not running")
        try:
            msg = decode(line)
        except ProtocolError:
            return
        self._handle(msg)

    # ---------------------------------------------------------------- internals

    def _reply(self, msg: Message | str) -> None:
        line = msg if isinstance(msg, str) else encode(msg)
        # Answer on the next loop iteration, like a real link would.
        assert self._loop is not None
        self._loop.call_soon(self._deliver, line)

    def _deliver(self, line: str) -> None:
        if self._connected:
            self._emit_line(line)

    def _handle(self, msg: Message) -> None:
        rec = self.recording
        assert rec is not None
        match msg:
            case Hello():
                self._reply(Hello(PROTOCOL_VERSION, rec.device or "Replay", rec.firmware or "-"))
            case Sync():
                for line in rec.cards:
                    self._reply(line)
                self._reply(Synced(len(rec.cards)))
                if self._play_task is None:
                    self._play_task = asyncio.ensure_future(self._play())
            case Heartbeat(seq=seq):
                self._reply(Heartbeat(seq))
            case Set(card_id=cid):
                self._reply(Ack(cid))
            case Map(card_id=cid):
                self._reply(Nak(cid, "REPLAY"))
            case EStop():
                self._reply(Event("ESTOP"))
            case Resume():
                self._reply(Event("RESUME"))
            case _:
                pass

    async def _play(self) -> None:
        rec = self.recording
        assert rec is not None and self._loop is not None
        start = self._loop.time()
        for t, line in rec.lines:
            delay = start + t / self.speed - self._loop.time()
            if delay > 0:
                await asyncio.sleep(delay)
            self._deliver(line)
        self.finished = True
        minutes, seconds = divmod(int(rec.duration), 60)
        self._deliver(encode(Log(f"Replay finished ({minutes}:{seconds:02d})")))
