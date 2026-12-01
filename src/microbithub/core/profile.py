"""Layout profiles: card order, titles, sizes, hidden cards, motor direction and drive.

Saved as ``.mhub.json`` so a layout can be shared between students. Files are
checked with pydantic when they load, so a hand-edited or broken file gives a
clear message instead of a half-applied layout.

Example::

    {
      "format": "microbithub-profile",
      "version": 1,
      "name": "Line follower",
      "cards": [
        {"id": "A1", "cols": 3},
        {"id": "M1", "title": "Left", "invert": true},
        {"id": "T1", "hidden": true}
      ],
      "drive": {"target": "motors", "left": "M1", "right": "M2", "speed": 60}
    }
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

PROFILE_FORMAT = "microbithub-profile"
PROFILE_SUFFIX = ".mhub.json"
#: Larger files are refused before parsing (a layout is a few kB).
MAX_PROFILE_BYTES = 1_000_000

#: Card size limits, in grid units.
MAX_COLS = 3
MAX_ROWS = 3

CardId = str  # same rule as the protocol: a letter, then up to 15 letters/digits/_
_ID_PATTERN = r"^[A-Za-z][A-Za-z0-9_]{0,15}$"


class ProfileError(Exception):
    """A profile file could not be read or is not valid."""


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class CardLayout(_Model):
    """How one card is shown. Omitted fields keep the card's defaults."""

    id: CardId = Field(pattern=_ID_PATTERN)
    #: Replaces the label the micro:bit declared.
    title: str | None = Field(default=None, max_length=40)
    #: Width in grid columns (None = the card type's default: 2 for charts, else 1).
    cols: int | None = Field(default=None, ge=1, le=MAX_COLS)
    rows: int = Field(default=1, ge=1, le=MAX_ROWS)
    hidden: bool = False
    #: Motors only: swap forwards and backwards (motors wired the other way round).
    invert: bool = False
    #: Wiring: the Motion:bit port or pin the micro:bit should use for this card
    #: ("M3", "S2", "P2"). Sent to the micro:bit on every connect (None = keep its own).
    port: str | None = Field(default=None, pattern=r"^[A-Za-z][0-9]{1,2}$")

    @field_validator("port")
    @classmethod
    def _upper_port(cls, value: str | None) -> str | None:
        return value.upper() if value else None

    @field_validator("title")
    @classmethod
    def _strip_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None


class DriveSettings(_Model):
    """Keyboard (WASD) and gamepad driving."""

    #: ``auto``: the first joystick card, else the first two motors.
    target: Literal["auto", "joystick", "motors", "off"] = "auto"
    joystick: CardId | None = Field(default=None, pattern=_ID_PATTERN)
    left: CardId | None = Field(default=None, pattern=_ID_PATTERN)
    right: CardId | None = Field(default=None, pattern=_ID_PATTERN)
    #: Top speed in percent of each motor's range.
    speed: int = Field(default=60, ge=10, le=100)
    keyboard: bool = True
    gamepad: bool = True


class Profile(_Model):
    format: Literal["microbithub-profile"] = PROFILE_FORMAT
    version: Literal[1] = 1
    name: str = Field(default="", max_length=80)
    #: Display order. Cards the device declares that are not listed come after.
    cards: list[CardLayout] = Field(default_factory=list, max_length=200)
    drive: DriveSettings = Field(default_factory=DriveSettings)

    @field_validator("cards")
    @classmethod
    def _unique_ids(cls, cards: list[CardLayout]) -> list[CardLayout]:
        seen: set[str] = set()
        for card in cards:
            if card.id in seen:
                raise ValueError(f"card {card.id} is listed twice")
            seen.add(card.id)
        return cards

    def to_json(self) -> str:
        data = self.model_dump(mode="json", exclude_defaults=True)
        # Always write the header, so the file says what it is.
        data = {"format": PROFILE_FORMAT, "version": 1, **data}
        data["cards"] = [
            {"id": c.id, **c.model_dump(mode="json", exclude_defaults=True)} for c in self.cards
        ]
        return json.dumps(data, indent=2, ensure_ascii=False) + "\n"

    @classmethod
    def from_json(cls, text: str) -> Profile:
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ProfileError(f"not a JSON file (line {exc.lineno}: {exc.msg})") from exc
        if not isinstance(data, dict) or data.get("format") != PROFILE_FORMAT:
            raise ProfileError('not a MicrobitHub layout (missing "format": "microbithub-profile")')
        try:
            return cls.model_validate(data)
        except ValidationError as exc:
            raise ProfileError(_describe(exc)) from exc


def _describe(exc: ValidationError) -> str:
    """One readable line per problem, e.g. ``cards → 2 → cols: must be ≤ 3``."""
    lines = []
    for err in exc.errors()[:5]:
        where = " → ".join(str(p) for p in err["loc"]) or "file"
        lines.append(f"{where}: {err['msg']}")
    more = exc.error_count() - len(lines)
    if more > 0:
        lines.append(f"… and {more} more")
    return "\n".join(lines)


def load_profile(path: str | Path) -> Profile:
    path = Path(path)
    try:
        if path.stat().st_size > MAX_PROFILE_BYTES:
            raise ProfileError("file is too large to be a layout")
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ProfileError(f"cannot read {path.name}: {exc.strerror or exc}") from exc
    except UnicodeDecodeError as exc:
        raise ProfileError("not a text file") from exc
    return Profile.from_json(text)


def save_profile(profile: Profile, path: str | Path) -> Path:
    """Write ``profile``; adds the ``.mhub.json`` suffix if the name has none."""
    path = Path(path)
    if not path.name.lower().endswith(".json"):
        path = path.with_name(path.name + PROFILE_SUFFIX)
    path.write_text(profile.to_json(), encoding="utf-8")
    return path
