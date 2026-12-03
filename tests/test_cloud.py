"""Cloud stage 1: settings, telemetry mapping, and no network on import."""

import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from microbithub.cloud import (
    CloudConfig,
    CloudConfigError,
    Telemetry,
    build_telemetry,
    load_config,
    load_token,
    save_config,
)
from microbithub.core.model import Card, CardType
from microbithub.core.session import DeviceSession
from microbithub.transport.sim import SimTransport, demo_cards

NOW = datetime(2026, 1, 1, 12, tzinfo=UTC)


def enabled(*cards):
    return CloudConfig(
        enabled=True, endpoint="https://api.example.com", device_id="school-kit-01", cards=cards
    )


# ------------------------------------------------------------------ settings


def test_disabled_by_default(tmp_path):
    config = load_config(tmp_path / "missing.json")
    assert config == CloudConfig()
    assert not config.enabled
    assert not config.cards


def test_round_trip(tmp_path):
    path = tmp_path / "cloud.json"
    save_config(enabled("M1", "A1"), path)
    assert load_config(path) == enabled("A1", "M1")
    assert json.loads(path.read_text(encoding="utf-8"))["cards"] == ["A1", "M1"]


def test_default_round_trip(tmp_path):
    save_config(CloudConfig(), tmp_path / "cloud.json")
    assert load_config(tmp_path / "cloud.json") == CloudConfig()


@pytest.mark.parametrize("missing", ["endpoint", "device_id"])
def test_enabling_needs_endpoint_and_device(missing):
    data = {"enabled": True, "endpoint": "https://api.example.com", "device_id": "kit"}
    del data[missing]
    with pytest.raises(ValidationError, match="enabled needs"):
        CloudConfig(**data)


@pytest.mark.parametrize(
    "endpoint",
    [
        "",
        "api.example.com",
        "http://api.example.com",
        "file:///etc/passwd",
        "https://",
        "https://user:pw@api.example.com",
        "https://api.example.com?token=x",
        "https://api.example.com/#x",
        "https://api.example.com:99999",
        "https://api.exam ple.com",
        "https://api.example.com/a\nb",
    ],
)
def test_bad_endpoints(endpoint):
    with pytest.raises(ValidationError):
        CloudConfig(endpoint=endpoint)


def test_endpoint_is_normalized():
    assert CloudConfig(endpoint=" https://a.example/v1/ ").endpoint == "https://a.example/v1"


@pytest.mark.parametrize("device_id", ["", "Kit", "a/b", "../x", "a b", "-a", "a" * 64, "kit\n"])
def test_bad_device_ids(device_id):
    with pytest.raises(ValidationError):
        CloudConfig(device_id=device_id)


@pytest.mark.parametrize(
    "text",
    ["", "not json", "[]", '{"version": 2}', '{"token": "s3cret"}', '{"endpoint": "s3cret"}'],
)
def test_bad_files_give_an_error_without_their_contents(tmp_path, text):
    path = tmp_path / "cloud.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(CloudConfigError) as info:
        load_config(path)
    assert "s3cret" not in str(info.value)


def test_unreadable_files(tmp_path):
    path = tmp_path / "cloud.json"
    path.write_bytes(b"\xff\xfe\xfa")
    with pytest.raises(CloudConfigError, match="text file"):
        load_config(path)
    path.write_bytes(b" " * 100_001)
    with pytest.raises(CloudConfigError, match="too large"):
        load_config(path)
    with pytest.raises(CloudConfigError):
        load_config(tmp_path)  # a directory


def test_token_comes_from_the_environment_and_is_hidden(monkeypatch):
    monkeypatch.delenv("MICROBITHUB_CLOUD_TOKEN", raising=False)
    assert load_token() is None
    monkeypatch.setenv("MICROBITHUB_CLOUD_TOKEN", " s3cret ")
    token = load_token()
    assert token.get_secret_value() == "s3cret"
    assert "s3cret" not in repr(token)


# ----------------------------------------------------------------- telemetry


def test_payload_matches_the_documented_shape():
    cards = [Card("A1", CardType.ANALOG_IN, 512), Card("M1", CardType.MOTOR, -20)]
    telemetry = build_telemetry(enabled("A1", "M1"), cards, "ble", now=NOW)
    assert json.loads(telemetry.model_dump_json()) == {
        "device_id": "school-kit-01",
        "timestamp": "2026-01-01T12:00:00Z",
        "connection": "ble",
        "values": {"A1": 512, "M1": -20},
    }


def test_nothing_is_built_when_disabled():
    config = CloudConfig(cards=["A1"])
    assert build_telemetry(config, demo_cards(), "usb") is None


def test_only_selected_cards_are_sent():
    assert build_telemetry(enabled(), demo_cards(), "usb") is None
    telemetry = build_telemetry(enabled("A1", "Z9"), demo_cards(), "usb")
    assert set(telemetry.values) == {"A1"}


def test_text_and_labels_are_never_sent():
    cards = [
        Card("A1", CardType.ANALOG_IN, 5, label="Aina's sensor"),
        Card("T1", CardType.TEXT_IN, "Aina"),
        Card("T2", CardType.TEXT_OUT, "Aina"),
        Card("B1", CardType.SOUND, "Aina"),
        Card("J1", CardType.JOYSTICK, "0,0"),
    ]
    telemetry = build_telemetry(enabled(*(c.id for c in cards)), cards, "sim")
    assert telemetry.values == {"A1": 5}
    assert "Aina" not in telemetry.model_dump_json()


@pytest.mark.parametrize("value", ["12", True, None, float("nan"), float("inf")])
def test_values_must_be_finite_numbers(value):
    with pytest.raises(ValidationError):
        Telemetry(device_id="kit", timestamp=NOW, connection="usb", values={"A1": value})


def test_timestamp_is_utc():
    local = datetime(2026, 1, 1, 20, tzinfo=timezone(timedelta(hours=8)))
    telemetry = Telemetry(device_id="kit", timestamp=local, connection="usb", values={"A1": 25.4})
    assert '"2026-01-01T12:00:00Z"' in telemetry.model_dump_json()
    with pytest.raises(ValidationError):
        Telemetry(device_id="kit", timestamp=datetime(2026, 1, 1), connection="usb", values={})


async def test_maps_a_live_session():
    session = DeviceSession(SimTransport(animate=False))
    await session.connect()
    try:
        await session.set_value("M1", 120)
        telemetry = build_telemetry(enabled("M1"), session.cards.values(), "sim")
    finally:
        await session.disconnect()
    assert telemetry.values == {"M1": 120}


# -------------------------------------------------------------------- import


def test_import_needs_no_network_or_qt():
    code = """
import socket, sys
def refuse(*args, **kwargs):
    raise AssertionError("network used")
socket.socket.connect = socket.create_connection = socket.getaddrinfo = refuse
import microbithub.cloud
assert "PySide6" not in sys.modules
"""
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
