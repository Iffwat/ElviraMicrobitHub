"""Plays the bundled sounds (siren, chime, beep) offline.

Names the app has no file for fall back to the system beep (once, or once a
second while looping). Qt Multimedia is imported on first use: if it is not
available (e.g. no audio libraries on a CI machine), every sound is the beep.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Protocol

from PySide6.QtCore import QObject, QTimer, QUrl
from PySide6.QtWidgets import QApplication

log = logging.getLogger(__name__)

SOUNDS_DIR = Path(__file__).resolve().parent.parent / "assets" / "sounds"
#: Names a SOUND card can ask for with a bundled file.
BUNDLED_SOUNDS = ("SIREN", "CHIME", "BEEP")
BEEP_LOOP_MS = 1000


def sound_file(name: str) -> Path | None:
    path = SOUNDS_DIR / f"{name.lower()}.wav"
    return path if name.upper() in BUNDLED_SOUNDS and path.is_file() else None


class Player(Protocol):
    def play(self, name: str, loop: bool) -> None: ...
    def stop(self) -> None: ...


class SoundPlayer(QObject):
    """Plays one sound at a time; a new sound replaces the current one."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._effects: dict[str, object] = {}
        self._current: object | None = None
        self._multimedia_ok: bool | None = None
        self._beep_timer = QTimer(self)
        self._beep_timer.setInterval(BEEP_LOOP_MS)
        self._beep_timer.timeout.connect(QApplication.beep)
        #: What the last play() used: "file" or "beep" (for tests and the status text).
        self.last_backend = ""

    def play(self, name: str, loop: bool) -> None:
        self.stop()
        effect = self._effect(name)
        if effect is not None:
            from PySide6.QtMultimedia import QSoundEffect

            effect.setLoopCount(QSoundEffect.Loop.Infinite.value if loop else 1)
            effect.play()
            self._current = effect
            self.last_backend = "file"
            return
        QApplication.beep()
        if loop:
            self._beep_timer.start()
        self.last_backend = "beep"

    def stop(self) -> None:
        self._beep_timer.stop()
        if self._current is not None:
            self._current.stop()
            self._current = None

    def _effect(self, name: str):
        path = sound_file(name)
        if path is None or not self._multimedia():
            return None
        key = name.upper()
        if key not in self._effects:
            from PySide6.QtMultimedia import QSoundEffect

            effect = QSoundEffect(self)
            effect.setSource(QUrl.fromLocalFile(str(path)))
            effect.setVolume(0.8)
            self._effects[key] = effect
        return self._effects[key]

    def _multimedia(self) -> bool:
        if self._multimedia_ok is None:
            try:
                from PySide6.QtMultimedia import QSoundEffect  # noqa: F401
            except ImportError as exc:  # pragma: no cover - depends on the machine
                log.warning("Qt Multimedia unavailable, using the system beep: %s", exc)
                self._multimedia_ok = False
            else:
                self._multimedia_ok = True
        return self._multimedia_ok
