"""Keyboard (WASD) and gamepad driving.

The inputs give a stick position (x = turn, y = forwards, each -1..1). The
drive controller turns it into values for its *target*:

* a ``JOYSTICK`` card: ``"x,y"`` (-100..100), mixed into motors by the firmware;
* two ``MOTOR`` cards (left, right): mixed here ("arcade drive").

Safety rules:

* Driving only touches its target while there is input. Back at the centre it
  sends 0 (with ACK) once and then leaves the cards alone, so sliders can be
  used normally.
* Releasing every key, the window losing focus, the gamepad being unplugged,
  the connection dropping and entering edit mode all bring the stick back to 0.
* Keyboard changes are sent with ACK; gamepad movement is streamed (no ACK,
  at most 20 updates/s per card) and the final 0 is sent with ACK.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtCore import Signal as QtSignal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QLineEdit,
    QPlainTextEdit,
    QTextEdit,
    QWidget,
)

from ..core.model import Card, CardType
from ..core.profile import DriveSettings
from .cards.joystick import AXIS_MAX, format_xy

#: Send interval while the stick moves (20 updates/s, the BLE budget per card).
TICK_MS = 50
#: With W+A (forwards and turning) the turn is gentler, so the robot curves.
KEYBOARD_CURVE_TURN = 0.5

DRIVE_KEYS = {Qt.Key.Key_W: "up", Qt.Key.Key_S: "down", Qt.Key.Key_A: "left", Qt.Key.Key_D: "right"}


@dataclass(frozen=True)
class DriveTarget:
    kind: str  # "joystick" or "motors"
    cards: tuple[str, ...]  # (joystick,) or (left, right)

    def describe(self) -> str:
        if self.kind == "joystick":
            return f"joystick {self.cards[0]}"
        return f"{self.cards[0]} (left) + {self.cards[1]} (right)"


def resolve_target(settings: DriveSettings, cards: dict[str, Card]) -> DriveTarget | None:
    """Pick what driving controls, from the settings and the cards that exist."""
    joysticks = [c.id for c in cards.values() if c.type is CardType.JOYSTICK]
    motors = [c.id for c in cards.values() if c.type is CardType.MOTOR]
    target = settings.target
    if target == "off":
        return None
    if target in ("auto", "joystick"):
        wanted = settings.joystick if settings.joystick in joysticks else None
        if wanted or joysticks:
            return DriveTarget("joystick", (wanted or joysticks[0],))
        if target == "joystick":
            return None
    left = settings.left if settings.left in motors else None
    right = settings.right if settings.right in motors else None
    if target == "motors" and left and right and left != right:
        return DriveTarget("motors", (left, right))
    if len(motors) >= 2:
        return DriveTarget("motors", (motors[0], motors[1]))
    return None


def arcade_mix(x: float, y: float) -> tuple[float, float]:
    """Stick position -> (left, right) motor power, each -1..1."""
    left, right = y + x, y - x
    biggest = max(1.0, abs(left), abs(right))
    return left / biggest, right / biggest


def keyboard_stick(pressed: set[str]) -> tuple[float, float]:
    x = (1.0 if "right" in pressed else 0.0) - (1.0 if "left" in pressed else 0.0)
    y = (1.0 if "up" in pressed else 0.0) - (1.0 if "down" in pressed else 0.0)
    if x and y:
        x *= KEYBOARD_CURVE_TURN
    return x, y


class DriveController(QObject):
    """Sends drive values through ``send(card_id, value, wait_ack)``.

    ``send`` gets values in user direction (the grid flips inverted motors).
    ``view_card(card_id)`` returns the card as the user sees it (for ranges).
    """

    #: Human-readable status for the status bar ("" when idle).
    statusChanged = QtSignal(str)

    def __init__(self, send, view_card, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._send = send
        self._view_card = view_card
        self.settings = DriveSettings()
        self.target: DriveTarget | None = None
        self.enabled = False  # connected, not editing, not replaying
        self.keys: set[str] = set()
        self.gamepad_xy = (0.0, 0.0)
        #: Last value sent per card while driving (empty = idle).
        self.sent: dict[str, object] = {}
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self.tick)

    # ----------------------------------------------------------------- setup

    def configure(self, settings: DriveSettings, cards: dict[str, Card]) -> None:
        target = resolve_target(settings, cards)
        if target != self.target or settings != self.settings:
            self.stop()  # never carry a held key over to another target
        self.settings = settings
        self.target = target

    def set_enabled(self, enabled: bool) -> None:
        if not enabled:
            self.stop()
            self.sent.clear()  # disconnected: nothing to bring back to 0 later
        self.enabled = enabled

    @property
    def active(self) -> bool:
        return bool(self.sent)

    # ---------------------------------------------------------------- inputs

    def key_event(self, key: str, pressed: bool) -> bool:
        """A drive key went down or up. Returns True if driving used it."""
        if pressed and not (self.enabled and self.settings.keyboard and self.target):
            return False
        if pressed:
            self.keys.add(key)
        elif key in self.keys:
            self.keys.discard(key)
        else:
            return False
        self.tick()
        return True

    def set_gamepad(self, x: float, y: float) -> None:
        if not (self.enabled and self.settings.gamepad and self.target):
            x, y = 0.0, 0.0
        self.gamepad_xy = (x, y)
        if (x, y) != (0.0, 0.0) and not self._timer.isActive():
            self._timer.start()
        self.tick()

    def stop(self) -> None:
        """Let go of everything: the robot gets 0 if it was being driven."""
        self.keys.clear()
        self.gamepad_xy = (0.0, 0.0)
        self.tick()

    # ---------------------------------------------------------------- output

    def stick(self) -> tuple[float, float, str]:
        """Current stick position and its source ("keyboard", "gamepad" or "")."""
        if self.keys:
            x, y = keyboard_stick(self.keys)
            return x, y, "keyboard"
        x, y = self.gamepad_xy
        return x, y, ("gamepad" if (x, y) != (0.0, 0.0) else "")

    def outputs(self, x: float, y: float) -> dict[str, object]:
        target = self.target
        if target is None:
            return {}
        speed = self.settings.speed / 100.0
        if target.kind == "joystick":
            jx, jy = round(x * speed * AXIS_MAX), round(y * speed * AXIS_MAX)
            return {target.cards[0]: format_xy(jx, jy)}
        left, right = arcade_mix(x, y)
        return {
            target.cards[0]: self._motor_value(target.cards[0], left * speed),
            target.cards[1]: self._motor_value(target.cards[1], right * speed),
        }

    def _motor_value(self, card_id: str, power: float) -> int:
        card = self._view_card(card_id)
        if card is None:
            return 0
        if power >= 0:
            return round(power * (card.max or 0))
        return round(-power * (card.min or 0))  # min is negative

    def tick(self) -> None:
        x, y, source = self.stick()
        if not self.enabled or self.target is None:
            x, y, source = 0.0, 0.0, ""
        idle = (x, y) == (0.0, 0.0)
        if idle and not self.sent:
            self._timer.stop()
            self.statusChanged.emit("")
            return
        values = self.outputs(x, y)
        wait_ack = idle or source == "keyboard"
        for card_id, value in values.items():
            if self.sent.get(card_id) != value:
                if self.enabled:
                    self._send(card_id, value, wait_ack)
                self.sent[card_id] = value
        if idle:
            self.sent.clear()
            self._timer.stop()
            self.statusChanged.emit("")
        else:
            label = "WASD" if source == "keyboard" else "gamepad"
            self.statusChanged.emit(f"Driving ({label}) → {self.target.describe()}")


class KeyboardDriveFilter(QObject):
    """Application-wide event filter that feeds W/A/S/D to the drive controller.

    Keys are only taken while ``window`` is the active window, no text box has
    focus and no modifier (Ctrl/Alt) is held, so Ctrl+S still saves and typing
    "wasd" in a text card types it. Releases are always delivered, so a key
    can never stay "stuck" down.
    """

    def __init__(self, window: QWidget, drive: DriveController) -> None:
        super().__init__(window)
        self.window = window
        self.drive = drive

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        etype = event.type()
        if etype in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            key = DRIVE_KEYS.get(Qt.Key(event.key()))  # type: ignore[attr-defined]
            if key is None:
                return False
            assert isinstance(event, QKeyEvent)
            if event.isAutoRepeat():
                return key in self.drive.keys  # swallow repeats of a key we hold
            if etype == QEvent.Type.KeyRelease:
                return self.drive.key_event(key, False)
            if not self._may_take(obj, event):
                return False
            return self.drive.key_event(key, True)
        if etype == QEvent.Type.ApplicationDeactivate or (
            etype == QEvent.Type.WindowDeactivate and obj is self.window
        ):
            self.drive.stop()
        return False

    def _may_take(self, obj: QObject, event: QKeyEvent) -> bool:
        mods = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        if mods & ~Qt.KeyboardModifier.ShiftModifier:
            return False
        if not isinstance(obj, QWidget) or obj.window() is not self.window:
            return False
        return not (_is_typing_target(obj) or _is_typing_target(QApplication.focusWidget()))


def _is_typing_target(widget: object) -> bool:
    """True for widgets where W/A/S/D are text (editable text boxes)."""
    if isinstance(widget, (QTextEdit, QPlainTextEdit)):
        return not widget.isReadOnly()
    if isinstance(widget, (QLineEdit, QAbstractSpinBox)):
        return True
    return isinstance(widget, QComboBox) and widget.isEditable()
