"""CSV logging, recording and replay (core + ReplayTransport, no GUI)."""

import asyncio
import csv
import io
import json

import pytest

from microbithub.core.logger import (
    CsvLogger,
    Recorder,
    Recording,
    RecordingError,
    read_recording,
)
from microbithub.core.model import Card, CardType
from microbithub.core.session import DeviceSession
from microbithub.transport.replay import ReplayTransport


def cards():
    return [
        Card("M1", CardType.MOTOR, 0, label="Left wheel"),
        Card("A1", CardType.ANALOG_IN, 100, label="Light, front"),
        Card("T1", CardType.TEXT_IN, "", label="Status"),
    ]


def test_csv_log(tmp_path):
    logger = CsvLogger(tmp_path / "run")
    assert logger.path.name == "run.csv"
    m1, a1, t1 = cards()
    a1.value = 512
    logger.log_value(a1)
    t1.value = "hello, world"
    logger.log_value(t1)
    logger.close()
    logger.log_value(m1)  # after close: ignored
    with logger.path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    assert rows[0] == ["elapsed_s", "time", "card", "label", "type", "value"]
    assert rows[1][2:] == ["A1", "Light, front", "ANALOG_IN", "512"]
    assert rows[2][2:] == ["T1", "Status", "TEXT_IN", "hello, world"]
    assert logger.rows == 2


def test_record_and_read_back(tmp_path):
    rec = Recorder(tmp_path / "s", cards(), device="Robot", firmware="2.0")
    a1 = cards()[1]
    a1.value = 700
    rec.value_changed(a1)
    rec.log("line, with comma")
    rec.event("ESTOP")
    rec.card_added(Card("D1", CardType.DIGITAL_IN, 1))
    rec.close()
    assert rec.path.suffix == ".mhubrec"

    loaded = read_recording(rec.path)
    assert loaded.device == "Robot" and loaded.firmware == "2.0"
    assert [line.split(":")[1].split(",")[0] for line in loaded.cards] == ["M1", "A1", "T1"]
    assert [line for _t, line in loaded.lines] == [
        "VAL:A1:700",
        "LOG:line%2C with comma",
        "EVT:ESTOP",
        "CARD:D1,DIGITAL_IN,1,0,1,",
    ]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "not a MicrobitHub recording"),
        ('{"format": "x"}\n', "not a MicrobitHub recording"),
        ('{"format": "microbithub-recording", "version": 2}\n', "version"),
        ('{"format": "microbithub-recording", "version": 1, "cards": ["VAL:A1:1"]}\n', "CARD"),
        ('{"format": "microbithub-recording", "version": 1}\n{"t": 1}\n', "line 2"),
        ('{"format": "microbithub-recording", "version": 1}\n{"t": 0, "line": "??"}\n', "line 2"),
    ],
)
def test_bad_recordings(text, message):
    with pytest.raises(RecordingError, match=message):
        read_recording(io.StringIO(text))


def test_reading_skips_lines_that_cannot_be_replayed():
    header = json.dumps({"format": "microbithub-recording", "version": 1, "cards": []})
    body = "\n".join(
        json.dumps(e)
        for e in [
            {"t": 0.5, "line": "HB:3"},  # not a device state line
            {"t": 0.2, "line": "VAL:A1:1"},  # goes back in time: clamped
            {"t": 0.6, "line": "VAL:A1:2"},
        ]
    )
    rec = read_recording(io.StringIO(header + "\n" + body + "\n\n"))
    assert rec.lines == [(0.2, "VAL:A1:1"), (0.6, "VAL:A1:2")]


async def test_replay_through_a_session():
    recording = Recording(
        device="Robot",
        firmware="2.0",
        created="",
        cards=["CARD:M1,MOTOR,0,-255,255,Left", "CARD:A1,ANALOG_IN,100,0,1023,Light"],
        lines=[(0.05, "VAL:A1:200"), (0.10, "LOG:hello"), (0.15, "VAL:A1:300")],
    )
    transport = ReplayTransport(recording, speed=2.0)
    session = DeviceSession(transport, heartbeat_interval=0.05)
    values, logs = [], []
    session.value_changed.connect(lambda c: values.append((c.id, c.value)))
    session.log_received.connect(logs.append)

    await session.connect()
    assert session.device_info.name == "Robot"
    assert set(session.cards) == {"M1", "A1"} and session.cards["A1"].value == 100

    # Values the PC sends are acknowledged (and do not change the replay).
    assert await session.set_value("M1", 100) is True

    for _ in range(100):
        if transport.finished and logs and logs[-1].startswith("Replay finished"):
            break
        await asyncio.sleep(0.01)
    assert ("A1", 200) in values and values[-1] == ("A1", 300)
    assert logs == ["hello", "Replay finished (0:00)"]
    assert session.latency_ms is not None  # heartbeats echoed

    await session.estop()
    await asyncio.sleep(0.02)
    assert session.estopped
    await session.disconnect()
    assert not transport.is_connected


async def test_replay_of_a_bad_file_fails_on_connect(tmp_path):
    path = tmp_path / "bad.mhubrec"
    path.write_text("nope", encoding="utf-8")
    with pytest.raises(RecordingError):
        await ReplayTransport(path).connect()
    with pytest.raises(ValueError):
        ReplayTransport(path, speed=0)
