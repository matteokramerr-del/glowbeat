"""Moving wallpaper: the album's colors and artwork slowly flowing behind the Glowbeat window's content.

It is drawn small and stretched, because everything in it is soft. When music pauses, or the
moving wallpaper is turned off, it holds still and costs nothing.
"""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QImage, QPainter, QRadialGradient

from .ui_kit import blur_image, cover_crop, rgbf

LOW_RES = 6  # draw at 1/6 size, then scale up; everything is soft so this looks identical


def render_living(w: int, h: int, t: float, cover_blur: QImage | None, palette, bass: float, energy: float,
                  style: str = "living", motion: float = 0.6) -> QImage:
    """One frame at low resolution. Pure function so it can be tested anywhere."""
    img = QImage(max(2, w), max(2, h), QImage.Format_RGB32)
    base = rgbf(palette[0]).darker(520) if palette else QColor(10, 10, 14)
    img.fill(base)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    sp = 0.25 + 1.2 * motion
    if cover_blur is not None and not cover_blur.isNull():
        p.save()
        zoom = 1.22 + 0.06 * math.sin(t * 0.06 * sp) + 0.03 * bass
        p.translate(w / 2 + w * 0.03 * math.sin(t * 0.045 * sp), h / 2 + h * 0.03 * math.cos(t * 0.037 * sp))
        p.rotate(3.0 * math.sin(t * 0.025 * sp))
        p.scale(zoom, zoom)
        side = max(w, h)
        p.setOpacity(1.0 if style == "cover" else 0.62)
        p.drawImage(QRectF(-side / 2, -side / 2, side, side), cover_blur)
        p.restore()
    if style != "cover" and palette:
        p.setCompositionMode(QPainter.CompositionMode_Screen)
        diag = math.hypot(w, h)
        for k in range(4):
            c = rgbf(palette[k % len(palette)])
            a = 0.13 + 0.05 * k
            cx = w * (0.5 + 0.36 * math.sin(t * a * sp + k * 1.7))
            cy = h * (0.5 + 0.32 * math.cos(t * (a * 0.8) * sp + k * 2.3))
            rad = diag * (0.32 + 0.06 * math.sin(t * 0.21 * sp + k) + 0.10 * bass)
            g = QRadialGradient(QPointF(cx, cy), rad)
            c1 = QColor(c)
            c1.setAlphaF(0.3 + 0.16 * energy)
            c2 = QColor(c)
            c2.setAlphaF(0.0)
            g.setColorAt(0, c1)
            g.setColorAt(1, c2)
            p.fillRect(QRectF(0, 0, w, h), g)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
    # soft vignette and a little darkening so the panels and lyrics stay readable
    v = QRadialGradient(QPointF(w / 2, h * 0.45), math.hypot(w, h) * 0.6)
    v.setColorAt(0.0, QColor(0, 0, 0, 95))
    v.setColorAt(1.0, QColor(0, 0, 0, 205))
    p.fillRect(QRectF(0, 0, w, h), v)
    p.end()
    return img


class Wallpaper:
    """The window's background. Call tick every frame and draw self.frame stretched over the window."""

    def __init__(self):
        self.frame: QImage | None = None
        self.cover_blur: QImage | None = None
        self.palette = []
        self.style = "living"
        self.motion = 0.6
        self.size = (0, 0)
        self._t = 0.0            # wallpaper time, only runs while it moves
        self._last = 0.0
        self._dirty = True

    def set_cover(self, img: QImage | None) -> None:
        if img is None or img.isNull():
            self.cover_blur = None
        else:
            self.cover_blur = blur_image(cover_crop(img, 96, 96), 6)
        self._dirty = True

    def set_palette(self, palette) -> None:
        self.palette = list(palette)
        self._dirty = True

    def set_look(self, style: str, motion: float) -> None:
        if (style, motion) != (self.style, self.motion):
            self.style, self.motion = style, motion
            self._dirty = True

    def tick(self, w: int, h: int, moving: bool, bass: float, energy: float, dt: float, fps: float = 30.0) -> bool:
        """Draws a new frame when it should. Returns True when the frame changed."""
        size = (max(2, w // LOW_RES), max(2, h // LOW_RES))
        if size != self.size:
            self.size = size
            self._dirty = True
        if moving:
            self._t += dt
        now = time.monotonic()
        if not self._dirty and (not moving or now - self._last < 1.0 / fps):
            return False
        self._last = now
        self._dirty = False
        self.frame = render_living(size[0], size[1], self._t, self.cover_blur, self.palette,
                                   bass if moving else 0.0, energy if moving else 0.0, self.style, self.motion)
        return True
