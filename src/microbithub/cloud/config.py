"""Cloud settings: opt-in, endpoint, device id and the cards to share.

The access token is deliberately not part of :class:`CloudConfig`, so saving
the settings can never write it to disk. Use :func:`load_token`.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)

TOKEN_ENV = "MICROBITHUB_CLOUD_TOKEN"
#: Larger files are refused before parsing (the settings are under 10 kB).
MAX_CONFIG_BYTES = 100_000

#: Chosen by the user, e.g. ``school-kit-01``. Safe to use as a URL path segment.
DeviceId = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")]
#: Same rule as the protocol: a letter, then up to 15 letters/digits/_
CardId = Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,15}$")]


class CloudConfigError(Exception):
    """The cloud settings could not be read or are not valid."""


class CloudConfig(BaseModel):
    # Input is kept out of error messages: someone may paste a token into a field.
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    version: Literal[1] = 1
    #: Opt-in. Needs an endpoint and a device id.
    enabled: bool = False
    endpoint: str | None = Field(default=None, max_length=500)
    device_id: DeviceId | None = None
    #: Cards whose values may leave this PC. Empty: none.
    cards: frozenset[CardId] = Field(default=frozenset(), max_length=200)

    @field_validator("endpoint")
    @classmethod
    def _check_endpoint(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if any(c.isspace() or not c.isprintable() for c in value):
            raise ValueError("must not contain spaces")
        url = urlsplit(value)
        if url.scheme != "https" or not url.hostname:
            raise ValueError("must be an https:// address")
        if url.username is not None or url.password is not None:
            raise ValueError("must not contain a user name or password")
        if "?" in value or "#" in value:
            raise ValueError("must not contain '?' or '#'")
        _ = url.port  # raises ValueError for a bad port
        return value.rstrip("/")

    @model_validator(mode="after")
    def _complete_when_enabled(self) -> CloudConfig:
        if self.enabled and not (self.endpoint and self.device_id):
            raise ValueError("enabled needs an endpoint and a device_id")
        return self


def load_config(path: str | Path) -> CloudConfig:
    """Read the settings. A missing file means the cloud is disabled."""
    path = Path(path)
    try:
        if path.stat().st_size > MAX_CONFIG_BYTES:
            raise CloudConfigError("file is too large to be cloud settings")
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return CloudConfig()
    except OSError as exc:
        raise CloudConfigError(f"cannot read {path.name}: {exc.strerror or exc}") from exc
    except UnicodeDecodeError as exc:
        raise CloudConfigError("not a text file") from exc
    try:
        return CloudConfig.model_validate_json(text)
    except ValidationError as exc:
        problems = (
            f"{'.'.join(str(p) for p in err['loc']) or 'file'}: {err['msg']}"
            for err in exc.errors(include_input=False)
        )
        # "from None": the original error's details could hold the file's contents.
        raise CloudConfigError("\n".join(problems)) from None


def save_config(config: CloudConfig, path: str | Path) -> None:
    data = config.model_copy(update={"cards": sorted(config.cards)})
    text = data.model_dump_json(indent=2, exclude_none=True, warnings=False)
    Path(path).write_text(text + "\n", encoding="utf-8")


def load_token() -> SecretStr | None:
    """The access token from the environment (None if not set).

    ``SecretStr`` keeps it out of logs and tracebacks.
    """
    token = os.environ.get(TOKEN_ENV, "").strip()
    return SecretStr(token) if token else None
