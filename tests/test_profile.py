"""Layout profiles (.mhub.json): round trip and validation."""

import json

import pytest

from microbithub.core.profile import (
    CardLayout,
    DriveSettings,
    Profile,
    ProfileError,
    load_profile,
    save_profile,
)


def test_round_trip(tmp_path):
    profile = Profile(
        name="Line follower",
        cards=[
            CardLayout(id="A1", cols=3),
            CardLayout(id="M1", title="  Left  ", invert=True),
            CardLayout(id="T1", hidden=True, rows=2),
        ],
        drive=DriveSettings(target="motors", left="M1", right="M2", speed=40),
    )
    path = save_profile(profile, tmp_path / "robot")
    assert path.name == "robot.mhub.json"
    loaded = load_profile(path)
    assert loaded == profile
    assert loaded.cards[1].title == "Left"  # stripped


def test_file_is_small_and_readable(tmp_path):
    path = save_profile(Profile(cards=[CardLayout(id="M1", invert=True)]), tmp_path / "a.mhub.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    # Defaults are left out, the header is always there.
    assert data == {
        "format": "microbithub-profile",
        "version": 1,
        "cards": [{"id": "M1", "invert": True}],
    }


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("not json", "not a JSON file"),
        ("[]", "not a MicrobitHub layout"),
        ('{"format": "other"}', "not a MicrobitHub layout"),
        ('{"format": "microbithub-profile", "version": 9}', "version"),
        ('{"format": "microbithub-profile", "cards": [{"id": "M1", "cols": 7}]}', "cols"),
        ('{"format": "microbithub-profile", "cards": [{"id": "1bad"}]}', "id"),
        ('{"format": "microbithub-profile", "cards": [{"id": "M1"}, {"id": "M1"}]}', "twice"),
        ('{"format": "microbithub-profile", "cards": [{"id": "M1", "colour": 1}]}', "colour"),
        ('{"format": "microbithub-profile", "drive": {"speed": 500}}', "speed"),
        ('{"format": "microbithub-profile", "drive": {"target": "fly"}}', "target"),
    ],
)
def test_bad_files_are_refused_with_a_reason(text, message):
    with pytest.raises(ProfileError, match=message):
        Profile.from_json(text)


def test_load_errors(tmp_path):
    with pytest.raises(ProfileError, match="cannot read"):
        load_profile(tmp_path / "missing.mhub.json")
    binary = tmp_path / "b.mhub.json"
    binary.write_bytes(b"\xff\xfe\x00garbage")
    with pytest.raises(ProfileError):
        load_profile(binary)


def test_validation_on_assignment():
    layout = CardLayout(id="M1")
    with pytest.raises(ValueError):
        layout.rows = 0
    layout.title = "   "
    assert layout.title is None
