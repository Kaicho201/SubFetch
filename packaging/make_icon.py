"""Generate a multi-resolution Windows .ico file for SubFetch using Qt."""

from __future__ import annotations

import os
import struct
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen


def render_icon_png(size: int) -> bytes:
    image = QImage(size, size, QImage.Format.Format_RGBA8888)
    image.fill(Qt.GlobalColor.transparent)

    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    margin = size * 0.06
    rect = QRectF(margin, margin, size - 2 * margin, size - 2 * margin)
    radius = size * 0.22

    grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
    grad.setColorAt(0.0, QColor("#1d4ed8"))
    grad.setColorAt(1.0, QColor("#0f172a"))
    p.setBrush(grad)
    p.setPen(QPen(QColor("#60a5fa"), max(1.0, size * 0.03)))
    p.drawRoundedRect(rect, radius, radius)

    # Subtitle caption lines
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#e2e8f0"))
    bar_h = max(2.0, size * 0.095)
    p.drawRoundedRect(QRectF(size * 0.22, size * 0.62, size * 0.56, bar_h), bar_h / 2, bar_h / 2)
    p.setBrush(QColor("#93c5fd"))
    p.drawRoundedRect(QRectF(size * 0.28, size * 0.76, size * 0.44, bar_h * 0.85), bar_h / 2, bar_h / 2)

    # Downward arrow (download badge)
    pen = QPen(QColor("#ffffff"), max(1.8, size * 0.09), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    cx = size * 0.5
    p.drawLine(QPointF(cx, size * 0.21), QPointF(cx, size * 0.47))
    p.drawLine(QPointF(size * 0.35, size * 0.36), QPointF(cx, size * 0.50))
    p.drawLine(QPointF(size * 0.65, size * 0.36), QPointF(cx, size * 0.50))

    p.end()

    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buf, "PNG")
    return bytes(buf.data())


def build_ico(sizes: list[int], out_path: Path) -> None:
    png_entries = [(sz, render_icon_png(sz)) for sz in sizes]
    header = struct.pack("<HHH", 0, 1, len(png_entries))
    offset = 6 + 16 * len(png_entries)
    dir_entries = bytearray()
    payload = bytearray()

    for sz, data in png_entries:
        dim = 0 if sz >= 256 else sz
        dir_entries.extend(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset))
        payload.extend(data)
        offset += len(data)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(header + bytes(dir_entries) + bytes(payload))


if __name__ == "__main__":
    app = QGuiApplication([])
    root = Path(__file__).resolve().parents[1]
    out = root / "assets" / "subfetch.ico"
    build_ico([256, 128, 64, 48, 32, 16], out)
    print(f"Generated {out} ({out.stat().st_size} bytes)")
