"""Tray icon by the clock: the album cover inside a ring that glows with the beat (the afterglow)."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient


def ring_icon(cover: QImage | None, accent, size: int = 64, glow: float = 0.5) -> QIcon:
    """glow 0..1 controls how bright and wide the ring is."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    col = QColor.fromRgbF(*accent) if not isinstance(accent, QColor) else QColor(accent)
    glow = max(0.0, min(1.0, glow))
    ring_w = size * (0.08 + 0.05 * glow)
    inset = size * 0.2
    inner = QRectF(inset, inset, size - 2 * inset, size - 2 * inset)
    if cover is not None and not cover.isNull():
        path = QPainterPath()
        path.addEllipse(inner)
        p.setClipPath(path)
        side = min(cover.width(), cover.height())
        src = QRectF((cover.width() - side) / 2, (cover.height() - side) / 2, side, side)
        p.drawImage(inner, cover, src)
        p.setClipping(False)
    else:
        g = QRadialGradient(size / 2, size / 2, size / 2)
        g.setColorAt(0.0, QColor(28, 26, 40))
        g.setColorAt(1.0, QColor(14, 14, 20))
        p.setBrush(QBrush(g))
        p.setPen(Qt.NoPen)
        p.drawEllipse(inner)
    r = QRectF(size * 0.1, size * 0.1, size * 0.8, size * 0.8)
    for k, (w_mul, a) in enumerate(((2.6, 0.16), (1.7, 0.3), (1.0, 0.95))):
        c = QColor(col)
        c.setAlphaF(min(1.0, a * (0.55 + 0.45 * glow)) if k < 2 else 0.75 + 0.25 * glow)
        p.setPen(QPen(c, ring_w * w_mul))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(r)
    p.end()
    return QIcon(pm)
