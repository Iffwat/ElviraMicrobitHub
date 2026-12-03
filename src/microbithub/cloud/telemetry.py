"""The cloud data model, and mapping cards to it.

Independent of the device protocol, so either can change without the other.

Only numeric values of cards the user selected are included. Text cards and
labels never are: they are free text and could hold a student's name.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from ..core.model import Card
from .config import CardId, CloudConfig, DeviceId

Connection = Literal["usb", "ble", "sim"]
Number = (
    Annotated[int, Field(strict=True)] | Annotated[float, Field(strict=True, allow_inf_nan=False)]
)


class Telemetry(BaseModel):
    """One snapshot of a device. ``model_dump_json()`` is the request body."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    device_id: DeviceId
    timestamp: AwareDatetime
    connection: Connection
    values: dict[CardId, Number] = Field(max_length=200)

    @field_validator("timestamp")
    @classmethod
    def _to_utc(cls, value: datetime) -> datetime:
        return value.astimezone(UTC)


def build_telemetry(
    config: CloudConfig,
    cards: Iterable[Card],
    connection: Connection,
    *,
    now: datetime | None = None,
) -> Telemetry | None:
    """Map ``cards`` to telemetry.

    Returns None if the cloud is disabled or no selected card has a number to send.
    """
    if not config.enabled or config.device_id is None:
        return None
    values = {c.id: c.value for c in cards if c.id in config.cards and not c.is_text}
    if not values:
        return None
    return Telemetry(
        device_id=config.device_id,
        timestamp=now or datetime.now(UTC),
        connection=connection,
        values=values,
    )
