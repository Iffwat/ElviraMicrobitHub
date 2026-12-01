"""Joystick card: a drag pad sending ``x,y`` (each -100..100, y up = forwards).

Dragging streams values (no ACK); letting go springs back to the centre and
sends ``0,0`` with ACK, so the robot stops when the mouse is released.
Keyboard (WASD) and gamepad driving move the knob through the normal value
updates.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtCore import Signal as QtSignal
from PySide6.QtGui import QColor, QMouseEvent, QPainter, QPalette, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from ...core.model import Card, Scalar
from .base import CardWidget

AXIS_MAX = 100


def parse_xy(value: object) -> tuple[int, int] | None:
    """``"30,-100"`` -> ``(30, -100)``, clamped. None if it is not two numbers."""
    parts = str(value).split(",")
    if len(parts) != 2:
        return None
    try:
        x, y = (int(round(float(p))) for p in parts)
    except ValueError:
        return None
    return (max(-AXIS_MAX, min(AXIS_MAX, x)), max(-AXIS_MAX, min(AXIS_MAX, y)))


def format_xy(x: int, y: int) -> str:
    return f"{x},{y}"


class JoystickPad(QWidget):
    """Round pad with a knob. Emits positions while dragged and on release."""

    moved = QtSignal(int, int)  # while dragging
    released = QtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(104, 104)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.x_value = 0
        self.y_value = 0
        self.dragging = False

    def set_position(self, x: int, y: int) -> None:
        self.x_value, self.y_value = x, y
        self.update()

    def _radius(self) -> float:
        return min(self.width(), self.height()) / 2 - 14

    def _to_xy(self, pos: QPointF) -> tuple[int, int]:
        c = QPointF(self.width() / 2, self.height() / 2)
        r = self._radius()
        dx, dy = (pos.x() - c.x()) / r, (c.y() - pos.y()) / r
        length = (dx * dx + dy * dy) ** 0.5
        if length > 1:
            dx, dy = dx / length, dy / length
        return round(dx * AXIS_MAX), round(dy * AXIS_MAX)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self.dragging = True
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self.set_position(*self._to_xy(event.position()))
            self.moved.emit(self.x_value, self.y_value)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self.dragging:
            x, y = self._to_xy(event.position())
            if (x, y) != (self.x_value, self.y_value):
                self.set_position(x, y)
                self.moved.emit(x, y)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self.dragging and event.button() == Qt.MouseButton.LeftButton:
            self.release()

    def release(self) -> None:
        if self.dragging:
            self.dragging = False
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self.set_position(0, 0)
            self.released.emit()

    def paintEvent(self, _event) -> None:
        pal = self.palette()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = QPointF(self.width() / 2, self.height() / 2)
        r = self._radius()
        p.setPen(QPen(pal.color(QPalette.ColorRole.Mid), 1.5))
        p.setBrush(pal.color(QPalette.ColorRole.Base))
        p.drawEllipse(c, r + 10, r + 10)
        p.drawLine(QPointF(c.x() - r, c.y()), QPointF(c.x() + r, c.y()))
        p.drawLine(QPointF(c.x(), c.y() - r), QPointF(c.x(), c.y() + r))
        knob = QPointF(c.x() + self.x_value / AXIS_MAX * r, c.y() - self.y_value / AXIS_MAX * r)
        colour = QColor("#2f80ed") if self.isEnabled() else pal.color(QPalette.ColorRole.Mid)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(colour)
        p.drawEllipse(QRectF(knob.x() - 11, knob.y() - 11, 22, 22))


class JoystickCard(CardWidget):
    def __init__(self, card: Card, parent: QWidget | None = None) -> None:
        super().__init__(card, parent)
        self.pad = JoystickPad()
        self.pad.moved.connect(self._on_moved)
        self.pad.released.connect(self._on_released)
        self.value_label = QLabel()
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.value_label.setStyleSheet("font-size: 16px; font-weight: 600;")
        hint = QLabel("drag, or\nWASD / gamepad")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setStyleSheet("color: palette(mid); font-size: 11px;")

        side = QVBoxLayout()
        side.addStretch()
        side.addWidget(self.value_label)
        side.addWidget(hint)
        side.addStretch()
        layout = QHBoxLayout(self)
        layout.addWidget(self.pad)
        layout.addLayout(side, 1)

        self.inputs.append(self.pad)
        self.show_value(card.value)

    def show_value(self, value: Scalar) -> None:
        xy = parse_xy(value) or (0, 0)
        if not self.pad.dragging:
            self.pad.set_position(*xy)
        self.value_label.setText(f"x {xy[0]}\ny {xy[1]}")

    def _on_moved(self, x: int, y: int) -> None:
        self.begin_interaction()
        self.value_label.setText(f"x {x}\ny {y}")
        self.stream(format_xy(x, y))

    def _on_released(self) -> None:
        self.value_label.setText("x 0\ny 0")
        self.commit(format_xy(0, 0))
        self.end_interaction()

    def release_controls(self) -> None:
        self.pad.release()  # springs back and sends 0,0
        super().release_controls()

    def set_live(self, live: bool) -> None:
        if not live and self.pad.dragging:
            self.pad.dragging = False
            self.pad.set_position(0, 0)
        super().set_live(live)
