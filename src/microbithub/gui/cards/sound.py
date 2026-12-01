"""Sound card: the micro:bit asks the PC to play a sound.

Values: ``PLAY:<NAME>[:ONCE|LOOP]`` or ``STOP`` (empty also means stop).
SIREN, CHIME and BEEP are bundled sound files; any other name plays the system
beep (once, or once per second while looping). See :mod:`..sounds`.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ...core.model import Card, Scalar
from ..sounds import Player, SoundPlayer
from .base import CardWidget


@dataclass(frozen=True)
class SoundCommand:
    action: str  # "PLAY" or "STOP"
    name: str = ""
    loop: bool = False


def parse_sound(value: object) -> SoundCommand | None:
    """Parse a SOUND card value. Returns None for values it does not understand."""
    text = str(value).strip().upper()
    if text in ("", "STOP"):
        return SoundCommand("STOP")
    parts = text.split(":")
    if parts[0] != "PLAY" or len(parts) < 2 or not parts[1]:
        return None
    mode = parts[2] if len(parts) > 2 else "ONCE"
    if mode not in ("ONCE", "LOOP"):
        return None
    return SoundCommand("PLAY", parts[1], mode == "LOOP")


class SoundCard(CardWidget):
    def __init__(self, card: Card, parent: QWidget | None = None) -> None:
        super().__init__(card, parent)
        #: Plays the sounds; tests replace it with a fake.
        self.player: Player = SoundPlayer(self)
        self.playing: SoundCommand | None = None
        self.play_count = 0

        self.status_label = QLabel()
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_label.setTextFormat(Qt.TextFormat.PlainText)
        self.status_label.setStyleSheet("font-size: 18px; font-weight: 600;")
        self.mute = QCheckBox("Mute")
        self.mute.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.mute.toggled.connect(self._on_mute)  # bound method: see SliderCard.add_button
        self.stop_button = QPushButton("Stop sound")
        self.stop_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.stop_button.clicked.connect(self.stop)

        row = QHBoxLayout()
        row.addWidget(self.mute)
        row.addStretch()
        row.addWidget(self.stop_button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.status_label)
        layout.addLayout(row)
        self._show_status()

    def update_card(self, card: Card) -> None:
        # Every VAL is a command (the same "PLAY:CHIME:ONCE" can arrive twice),
        # so handle it even when the value did not change.
        self.card = card
        self.show_value(card.value)

    def show_value(self, value: Scalar) -> None:
        cmd = parse_sound(value)
        if cmd is None:
            self.status_label.setText(f"? {value}")
            return
        if cmd.action == "STOP":
            self.stop()
            return
        if self.mute.isChecked():
            self.stop()
            self.status_label.setText(f"♪ {cmd.name} (muted)")
            return
        self.playing = cmd
        self.play_count += 1
        self.player.play(cmd.name, cmd.loop)
        if cmd.loop:
            self._show_status()
        else:
            self.playing = None
            self.status_label.setText(f"♪ {cmd.name} (once)")

    def _on_mute(self, muted: bool) -> None:
        if muted:
            self.stop()

    def stop(self) -> None:
        self.player.stop()
        self.playing = None
        self._show_status()

    def set_live(self, live: bool) -> None:
        super().set_live(live)
        if not live:
            self.stop()

    def _show_status(self) -> None:
        if self.playing is not None and self.playing.loop:
            self.status_label.setText(f"♪ {self.playing.name} (looping)")
        else:
            self.status_label.setText("silent")
