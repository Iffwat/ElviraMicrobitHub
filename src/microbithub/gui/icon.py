"""The app icon, and the Windows taskbar identity that makes it show."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtGui import QIcon

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
#: Windows groups taskbar buttons by this ID. Without it a ``python -m``
#: run shows Python's icon on the taskbar instead of ours.
APP_USER_MODEL_ID = "MicrobitHub.Dashboard"


def icon_path() -> Path:
    """The .ico (all sizes) if present, else the 256 px PNG."""
    ico = ASSETS_DIR / "icon.ico"
    return ico if ico.exists() else ASSETS_DIR / "icon.png"


def app_icon() -> QIcon:
    return QIcon(str(icon_path()))


def set_windows_app_id() -> None:
    """Give the process its own taskbar identity (no-op elsewhere or on failure)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (AttributeError, OSError):
        pass
