"""CSV data logging, and recording sessions for replay.

Both are fed from the session's signals (``value_changed`` and friends), so
they log what the dashboard saw: values from the micro:bit and values the PC
set. They keep working across reconnects.

CSV (one row per change, easy to filter or pivot in a spreadsheet)::

    elapsed_s,time,card,label,type,value
    0.000,2026-12-01 10:15:02.120,A1,Light sensor,ANALOG_IN,512

Recording (``.mhubrec``, JSON lines). The first line is a header with the
device and its cards at the moment recording started; every following line is
one protocol line from the device, with its time since the start::

    {"format": "microbithub-recording", "version": 1, "device": "...", "cards": ["CARD:..."]}
    {"t": 0.051, "line": "VAL:A1:515"}
"""

from __future__ import annotations

import csv
import io
import json
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .model import Card
from .protocol import CardDef, Event, Log, ProtocolError, Value, decode, encode

RECORDING_FORMAT = "microbithub-recording"
RECORDING_SUFFIX = ".mhubrec"
CSV_HEADER = ("elapsed_s", "time", "card", "label", "type", "value")


def _with_suffix(path: str | Path, suffix: str) -> Path:
    path = Path(path)
    return path if path.suffix.lower() == suffix else path.with_name(path.name + suffix)


class CsvLogger:
    """Appends one CSV row per value change. Flushes about once a second."""

    FLUSH_INTERVAL = 1.0

    def __init__(self, path: str | Path) -> None:
        self.path = _with_suffix(path, ".csv")
        # utf-8-sig: Excel then shows labels with accents correctly.
        self._file = self.path.open("w", newline="", encoding="utf-8-sig")
        self._writer = csv.writer(self._file)
        self._writer.writerow(CSV_HEADER)
        self._start = time.monotonic()
        self._last_flush = self._start
        self.rows = 0

    @property
    def is_open(self) -> bool:
        return not self._file.closed

    def log_value(self, card: Card) -> None:
        if self._file.closed:
            return
        now = time.monotonic()
        stamp = datetime.now().isoformat(sep=" ", timespec="milliseconds")
        self._writer.writerow(
            (f"{now - self._start:.3f}", stamp, card.id, card.label, card.type.value, card.value)
        )
        self.rows += 1
        if now - self._last_flush >= self.FLUSH_INTERVAL:
            self._file.flush()
            self._last_flush = now

    def close(self) -> None:
        if not self._file.closed:
            self._file.close()


class Recorder:
    """Records what the device shows, to replay it later with ``ReplayTransport``.

    Args:
        cards: the cards at the start (their current values become the start values).
    """

    def __init__(
        self,
        path: str | Path,
        cards: Iterable[Card],
        *,
        device: str = "",
        firmware: str = "",
    ) -> None:
        self.path = _with_suffix(path, RECORDING_SUFFIX)
        header = {
            "format": RECORDING_FORMAT,
            "version": 1,
            "created": datetime.now().isoformat(timespec="seconds"),
            "device": device,
            "firmware": firmware,
            "cards": [_card_line(c) for c in cards],
        }
        self._file = self.path.open("w", encoding="utf-8", newline="\n")
        self._file.write(json.dumps(header, ensure_ascii=False) + "\n")
        self._start = time.monotonic()
        self._last_flush = self._start
        self.lines = 0

    @property
    def is_open(self) -> bool:
        return not self._file.closed

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self._start

    def card_added(self, card: Card) -> None:
        self._write(_card_line(card))

    def value_changed(self, card: Card) -> None:
        self._write(encode(Value(card.id, card.value)))

    def log(self, text: str) -> None:
        self._write(encode(Log(text)))

    def event(self, name: str) -> None:
        self._write(encode(Event(name)))

    def _write(self, line: str) -> None:
        if self._file.closed:
            return
        now = time.monotonic()
        entry = {"t": round(now - self._start, 3), "line": line}
        self._file.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self.lines += 1
        if now - self._last_flush >= 1.0:
            self._file.flush()
            self._last_flush = now

    def close(self) -> None:
        if not self._file.closed:
            self._file.close()


def _card_line(card: Card) -> str:
    return encode(CardDef(card.id, card.type, card.value, card.min, card.max, card.label))


class RecordingError(Exception):
    """A recording file could not be read."""


@dataclass
class Recording:
    device: str
    firmware: str
    created: str
    #: ``CARD:`` lines declared at the start.
    cards: list[str]
    #: ``(seconds since start, protocol line)``, in time order.
    lines: list[tuple[float, str]] = field(default_factory=list)

    @property
    def duration(self) -> float:
        return self.lines[-1][0] if self.lines else 0.0


#: Device lines a recording may contain (anything else is ignored on replay).
_REPLAYABLE = (CardDef, Value, Log, Event)


def read_recording(source: str | Path | io.TextIOBase) -> Recording:
    """Load and check a ``.mhubrec`` file. Bad lines raise :class:`RecordingError`."""
    if isinstance(source, (str, Path)):
        try:
            with Path(source).open(encoding="utf-8") as f:
                return read_recording(f)
        except OSError as exc:
            raise RecordingError(f"cannot read {Path(source).name}: {exc.strerror}") from exc
        except UnicodeDecodeError as exc:
            raise RecordingError("not a text file") from exc

    def fail(lineno: int, why: str) -> RecordingError:
        return RecordingError(f"line {lineno}: {why}")

    first = source.readline()
    try:
        header = json.loads(first)
    except json.JSONDecodeError:
        header = None
    if not isinstance(header, dict) or header.get("format") != RECORDING_FORMAT:
        raise RecordingError("not a MicrobitHub recording")
    if header.get("version") != 1:
        raise RecordingError(f"unsupported recording version {header.get('version')!r}")
    cards = header.get("cards", [])
    if not isinstance(cards, list) or not all(isinstance(c, str) for c in cards):
        raise fail(1, '"cards" must be a list of CARD lines')
    for line in cards:
        try:
            if not isinstance(decode(line), CardDef):
                raise fail(1, f"not a CARD line: {line!r}")
        except ProtocolError as exc:
            raise fail(1, f"bad card {line!r}: {exc}") from exc
    rec = Recording(
        device=str(header.get("device", "")),
        firmware=str(header.get("firmware", "")),
        created=str(header.get("created", "")),
        cards=cards,
    )

    last_t = 0.0
    for lineno, raw in enumerate(source, start=2):
        if not raw.strip():
            continue
        try:
            entry = json.loads(raw)
            t, line = float(entry["t"]), str(entry["line"])
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            raise fail(lineno, 'expected {"t": seconds, "line": text}') from exc
        try:
            msg = decode(line)
        except ProtocolError as exc:
            raise fail(lineno, f"bad line {line!r}: {exc}") from exc
        if not isinstance(msg, _REPLAYABLE):
            continue
        t = max(t, last_t)  # keep time moving forwards
        last_t = t
        rec.lines.append((t, line))
    return rec
