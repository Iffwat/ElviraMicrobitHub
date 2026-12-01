"""Dark and light themes.

``system`` keeps the platform's own style and colours. ``light`` and ``dark``
use Qt's Fusion style with a fixed palette, so they look the same on every PC
(useful on a classroom projector). Widgets that draw their own colours (the
charts) follow the palette when it changes.
"""

from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

THEMES = ("system", "light", "dark")
THEME_LABELS = {"system": "System", "light": "Light", "dark": "Dark"}

_state: dict[str, object] = {}


def _dark_palette() -> QPalette:
    p = QPalette()
    window, base, text = QColor(37, 39, 43), QColor(28, 29, 32), QColor(228, 230, 233)
    disabled = QColor(120, 123, 128)
    roles = {
        QPalette.ColorRole.Window: window,
        QPalette.ColorRole.WindowText: text,
        QPalette.ColorRole.Base: base,
        QPalette.ColorRole.AlternateBase: QColor(44, 46, 51),
        QPalette.ColorRole.ToolTipBase: QColor(52, 54, 60),
        QPalette.ColorRole.ToolTipText: text,
        QPalette.ColorRole.PlaceholderText: disabled,
        QPalette.ColorRole.Text: text,
        QPalette.ColorRole.Button: QColor(50, 52, 57),
        QPalette.ColorRole.ButtonText: text,
        QPalette.ColorRole.BrightText: QColor(255, 90, 90),
        QPalette.ColorRole.Light: QColor(70, 72, 78),
        QPalette.ColorRole.Midlight: QColor(58, 60, 66),
        QPalette.ColorRole.Mid: QColor(130, 134, 140),
        QPalette.ColorRole.Dark: QColor(20, 21, 23),
        QPalette.ColorRole.Shadow: QColor(0, 0, 0),
        QPalette.ColorRole.Highlight: QColor(47, 128, 237),
        QPalette.ColorRole.HighlightedText: QColor(255, 255, 255),
        QPalette.ColorRole.Link: QColor(90, 160, 255),
    }
    for role, colour in roles.items():
        p.setColor(role, colour)
    for role in (
        QPalette.ColorRole.WindowText,
        QPalette.ColorRole.Text,
        QPalette.ColorRole.ButtonText,
    ):
        p.setColor(QPalette.ColorGroup.Disabled, role, disabled)
    p.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Button, QColor(42, 44, 48))
    return p


def _light_palette(app: QApplication) -> QPalette:
    p = app.style().standardPalette()
    # Fusion's default "mid" is very light; card hints use it as text colour.
    p.setColor(QPalette.ColorRole.Mid, QColor(120, 120, 120))
    return p


def apply_theme(name: str, app: QApplication | None = None) -> str:
    """Switch the whole application to theme ``name``. Returns the theme applied."""
    app = app or QApplication.instance()
    if name not in THEMES:
        name = "system"
    if "style" not in _state:
        # Remember the platform look, to go back to it for "system".
        _state["style"] = app.style().name()
        _state["palette"] = QPalette(app.palette())
    if name == "system":
        app.setStyle(str(_state["style"]))
        app.setPalette(_state["palette"])  # type: ignore[arg-type]
    else:
        app.setStyle("Fusion")
        app.setPalette(_dark_palette() if name == "dark" else _light_palette(app))
    # Widgets with their own style sheet (big value labels, LEDs) keep the old
    # palette's colours until they are polished again.
    for widget in app.allWidgets():
        if widget.styleSheet():
            style = widget.style()
            style.unpolish(widget)
            style.polish(widget)
            widget.update()
    _state["current"] = name
    return name


def current_theme() -> str:
    return str(_state.get("current", "system"))


def is_dark(palette: QPalette) -> bool:
    return palette.color(QPalette.ColorRole.Window).lightness() < 128
