"""Generate the app icon (assets/icon.png and assets/icon.ico).

Drawn with Qt here rather than made in an image editor, so it is ours to ship
and easy to change. Run again after changing the drawing:

    python -m microbithub.devtools.make_icon

The .ico holds one PNG per size (Windows Vista and later read PNG entries),
so no image library besides Qt is needed.
"""

from __future__ import annotations

import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPen

ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)

BLUE_TOP = QColor("#3b8ff5")
BLUE_BOTTOM = QColor("#1f5fc0")
BOARD = QColor("#ffffff")
LED = QColor("#1b2a41")


def render(size: int) -> QImage:
    """The icon at ``size`` x ``size`` pixels, drawn on a 256-unit canvas."""
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 256, size / 256)

    # Background: a blue rounded square.
    gradient = QLinearGradient(0, 0, 0, 256)
    gradient.setColorAt(0, BLUE_TOP)
    gradient.setColorAt(1, BLUE_BOTTOM)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(gradient)
    p.drawRoundedRect(QRectF(8, 8, 240, 240), 52, 52)

    # A micro:bit-like board with its two "eyes".
    p.setBrush(BOARD)
    p.drawRoundedRect(QRectF(40, 92, 176, 124), 28, 28)
    p.setBrush(LED)
    p.drawRoundedRect(QRectF(78, 126, 30, 46), 12, 12)
    p.drawRoundedRect(QRectF(148, 126, 30, 46), 12, 12)

    # Wireless arcs above the board (the "hub" talking to the robot).
    if size >= 24:  # too small to read at 16 px: leave them out
        pen = QPen(BOARD, 14, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        centre = QPointF(128, 84)
        for radius in (22, 46):
            box = QRectF(centre.x() - radius, centre.y() - radius, 2 * radius, 2 * radius)
            p.drawArc(box, 50 * 16, 80 * 16)  # Qt angles are in 1/16 degree
    p.end()
    return image


def png_bytes(image: QImage) -> bytes:
    data = QByteArray()
    buf = QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG")
    buf.close()
    return bytes(data.data())


def ico_bytes(pngs: dict[int, bytes]) -> bytes:
    """An .ico file with one PNG entry per size."""
    header = struct.pack("<HHH", 0, 1, len(pngs))  # reserved, type 1 = icon, count
    entries = b""
    offset = 6 + 16 * len(pngs)
    for size, data in pngs.items():
        dim = 0 if size >= 256 else size  # 0 means 256
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    return header + entries + b"".join(pngs.values())


def main() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    pngs = {size: png_bytes(render(size)) for size in ICO_SIZES}
    (ASSETS_DIR / "icon.png").write_bytes(pngs[256])
    (ASSETS_DIR / "icon.ico").write_bytes(ico_bytes(pngs))
    print(f"Wrote {ASSETS_DIR / 'icon.png'} and icon.ico ({', '.join(map(str, ICO_SIZES))} px)")


if __name__ == "__main__":
    main()
