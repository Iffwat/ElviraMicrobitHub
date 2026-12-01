"""Check that a build contains everything MicrobitHub loads later.

The plain smoke test only opens the window. Sounds (Qt Multimedia), charts,
the gamepad (pygame), Bluetooth (bleak) and USB serial are loaded later, so a
part missing from the .exe would only show up when someone uses it. This
check loads each of them once:

    MicrobitHub.exe --check-bundle report.txt     (the exe has no console)
    python -m microbithub --check-bundle -        (print to the terminal)

Exit code 0 when everything loaded.
"""

from __future__ import annotations

import sys
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str


def _wait(condition: Callable[[], bool], seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QApplication.processEvents()
        if condition():
            return True
        time.sleep(0.02)
    return condition()


def check_assets() -> str:
    from ..gui.icon import ASSETS_DIR
    from ..gui.sounds import BUNDLED_SOUNDS, sound_file

    missing = [n for n in BUNDLED_SOUNDS if sound_file(n) is None]
    for name in ("icon.ico", "icon.png"):
        if not (ASSETS_DIR / name).exists():
            missing.append(name)
    if missing:
        raise RuntimeError(f"missing: {', '.join(missing)}")
    return f"{len(BUNDLED_SOUNDS)} sounds, icon"


def check_icon() -> str:
    from ..gui.icon import app_icon

    icon = app_icon()
    sizes = sorted(s.width() for s in icon.availableSizes())
    if icon.isNull() or not sizes:
        raise RuntimeError("icon did not load (Qt image format plugins missing?)")
    return f"sizes {sizes}"


def check_sounds() -> str:
    from PySide6.QtMultimedia import QMediaDevices, QSoundEffect

    from ..gui.sounds import sound_file

    effect = QSoundEffect()
    if not QMediaDevices.audioOutputs():
        # CI machines have no sound card: QSoundEffect then always reports Error.
        # Qt Multimedia itself loaded, which is what this check is about.
        return "Qt Multimedia loaded (no audio output device: playback not tried)"
    effect.setSource(QUrl.fromLocalFile(str(sound_file("chime"))))
    done = _wait(lambda: effect.status() != QSoundEffect.Status.Loading, 5.0)
    status = effect.status()
    if status == QSoundEffect.Status.Error:
        raise RuntimeError("chime.wav could not be loaded")
    return f"Qt Multimedia loaded, chime.wav {status.name}" + ("" if done else " (still loading)")


def check_chart() -> str:
    import pyqtgraph as pg

    plot = pg.PlotWidget()
    plot.plot([0, 1, 2, 3], [0, 3, 1, 2])
    plot.resize(200, 120)
    image = plot.grab()
    if image.isNull():
        raise RuntimeError("chart did not render")
    return f"pyqtgraph {pg.__version__}"


def check_gamepad() -> str:
    from ..input.gamepad import PygameBackend

    backend = PygameBackend()  # raises if pygame / SDL is missing
    pads = backend.pygame.joystick.get_count()
    return f"pygame {backend.pygame.version.ver}, {pads} gamepad(s) connected"


def check_bluetooth() -> str:
    from bleak import BleakClient, BleakScanner  # noqa: F401

    if sys.platform == "win32":
        from bleak.backends.winrt.scanner import BleakScannerWinRT  # noqa: F401
    return "bleak loaded" + (" (WinRT backend)" if sys.platform == "win32" else "")


def check_serial() -> str:
    from serial.tools import list_ports

    return f"{len(list_ports.comports())} serial port(s)"


CHECKS: list[tuple[str, Callable[[], str]]] = [
    ("assets", check_assets),
    ("icon", check_icon),
    ("sounds", check_sounds),
    ("chart", check_chart),
    ("gamepad", check_gamepad),
    ("bluetooth", check_bluetooth),
    ("serial", check_serial),
]


def run_checks() -> list[CheckResult]:
    QApplication.instance() or QApplication([])
    results = []
    for name, check in CHECKS:
        try:
            results.append(CheckResult(name, True, check()))
        except Exception as exc:  # noqa: BLE001 - report every failure
            detail = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
            results.append(CheckResult(name, False, detail))
    return results


def report(results: list[CheckResult]) -> str:
    lines = [f"{'OK  ' if r.ok else 'FAIL'} {r.name:<10} {r.detail}" for r in results]
    failed = sum(not r.ok for r in results)
    lines.append("All parts loaded." if not failed else f"{failed} check(s) failed.")
    return "\n".join(lines) + "\n"


def main(out: str) -> int:
    results = run_checks()
    text = report(results)
    if out == "-":
        print(text, end="")
    else:
        Path(out).write_text(text, encoding="utf-8")
    return 0 if all(r.ok for r in results) else 1
