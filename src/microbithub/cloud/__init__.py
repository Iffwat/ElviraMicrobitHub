"""Optional cloud layer (see ``docs/cloud/README.md``). Off by default.

Stage 1: settings and the telemetry model only. Nothing here opens a network
connection, and it does not depend on Qt.
"""

from .config import CloudConfig, CloudConfigError, load_config, load_token, save_config
from .telemetry import Telemetry, build_telemetry

__all__ = [
    "CloudConfig",
    "CloudConfigError",
    "Telemetry",
    "build_telemetry",
    "load_config",
    "load_token",
    "save_config",
]
