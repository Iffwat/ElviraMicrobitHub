"""Gamepad input (pygame's joystick module), polled from a Qt timer.

Left stick (or the D-pad) drives; button B / Circle (button 1) is the
emergency stop. Unplugging the gamepad brings the stick back to the centre.

The backend is swappable so tests can use a fake gamepad, and pygame is only
imported when a real backend is created.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from typing import Protocol

from PySide6.QtCore import QObject, QTimer
from PySide6.QtCore import Signal as QtSignal

log = logging.getLogger(__name__)

POLL_MS = 20
DEADZONE = 0.15
#: Positions are rounded to this step, so a resting stick does not jitter.
STEP = 0.05
ESTOP_BUTTON = 1  # B on Xbox-style pads, Circle on PlayStation pads


@dataclass
class PadState:
    name: str
    x: float = 0.0  # -1 left .. 1 right
    y: float = 0.0  # -1 back .. 1 forwards
    buttons: frozenset[int] = field(default_factory=frozenset)


class GamepadBackend(Protocol):
    def poll(self) -> PadState | None:
        """The first gamepad's state, or None if none is connected."""
        ...

    def close(self) -> None: ...


def shape_axis(value: float) -> float:
    """Dead zone around the centre, rescaled so the edge is still ±1, then stepped."""
    if abs(value) < DEADZONE:
        return 0.0
    sign = 1.0 if value > 0 else -1.0
    scaled = (abs(value) - DEADZONE) / (1.0 - DEADZONE)
    return sign * min(1.0, round(scaled / STEP) * STEP)


class PygameBackend:
    """Reads the first gamepad with pygame (SDL)."""

    def __init__(self) -> None:
        # Our window is not an SDL window: let SDL deliver gamepad input anyway.
        os.environ.setdefault("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1")
        os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
        import pygame

        self.pygame = pygame
        try:
            pygame.display.init()  # needed for the event pump; no window is opened
        except pygame.error:
            os.environ["SDL_VIDEODRIVER"] = "dummy"
            pygame.display.init()
        pygame.joystick.init()
        self.pad = None
        self._rescan()

    def _rescan(self) -> None:
        pg = self.pygame
        self.pad = pg.joystick.Joystick(0) if pg.joystick.get_count() > 0 else None
        if self.pad is not None:
            self.pad.init()

    def poll(self) -> PadState | None:
        pg = self.pygame
        for event in pg.event.get():
            if event.type in (pg.JOYDEVICEADDED, pg.JOYDEVICEREMOVED):
                self._rescan()
        pad = self.pad
        if pad is None:
            return None
        try:
            x = pad.get_axis(0) if pad.get_numaxes() > 0 else 0.0
            y = -pad.get_axis(1) if pad.get_numaxes() > 1 else 0.0
            if pad.get_numhats() > 0 and abs(x) < DEADZONE and abs(y) < DEADZONE:
                hx, hy = pad.get_hat(0)
                x, y = float(hx), float(hy)
            buttons = frozenset(i for i in range(pad.get_numbuttons()) if pad.get_button(i))
            return PadState(pad.get_name(), x, y, buttons)
        except pg.error:  # unplugged between the event and the read
            self._rescan()
            return None

    def close(self) -> None:
        self.pygame.joystick.quit()


def create_backend() -> GamepadBackend | None:
    """A pygame backend, or None (logged) if pygame is missing or SDL fails."""
    try:
        return PygameBackend()
    except Exception as exc:  # noqa: BLE001 - gamepad support is optional
        log.warning("Gamepad support unavailable: %s", exc)
        return None


class GamepadPoller(QObject):
    stickMoved = QtSignal(float, float)  # x, y after dead zone (only on change)
    estopPressed = QtSignal()
    #: Gamepad name when one appears, "" when it goes away.
    connectedChanged = QtSignal(str)

    def __init__(self, backend: GamepadBackend, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.backend = backend
        self.name = ""
        self.xy = (0.0, 0.0)
        self._buttons: frozenset[int] = frozenset()
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self.poll)

    def start(self) -> None:
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()
        self._set_xy(0.0, 0.0)

    @property
    def running(self) -> bool:
        return self._timer.isActive()

    def poll(self) -> None:
        try:
            state = self.backend.poll()
        except Exception:  # noqa: BLE001 - a broken backend must not stop the GUI
            log.exception("gamepad poll failed")
            state = None
        name = state.name if state else ""
        if name != self.name:
            self.name = name
            self.connectedChanged.emit(name)
        if state is None:
            self._buttons = frozenset()
            self._set_xy(0.0, 0.0)
            return
        pressed = state.buttons - self._buttons
        self._buttons = state.buttons
        if ESTOP_BUTTON in pressed:
            self.estopPressed.emit()
        self._set_xy(shape_axis(state.x), shape_axis(state.y))

    def _set_xy(self, x: float, y: float) -> None:
        if (x, y) != self.xy:
            self.xy = (x, y)
            self.stickMoved.emit(x, y)

    def close(self) -> None:
        self._timer.stop()
        try:
            self.backend.close()
        except Exception:  # noqa: BLE001
            pass
