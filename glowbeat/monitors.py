"""Which monitor shows what, and the monitor picker drawn in settings."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .ui_kit import font, with_alpha


def screens() -> list:
    return list(QGuiApplication.screens())


def key(sc) -> str:
    return sc.name() if sc is not None else ""


def number(sc) -> int:
    """1 based number in left to right order, like Windows display settings."""
    ordered = sorted(screens(), key=lambda s: (s.geometry().x(), s.geometry().y()))
    for i, s in enumerate(ordered):
        if s is sc or s.name() == sc.name():
            return i + 1
    return 0


def physical_size(sc) -> tuple[int, int]:
    g = sc.geometry()
    dpr = sc.devicePixelRatio()
    return int(round(g.width() * dpr)), int(round(g.height() * dpr))


def label(sc) -> str:
    w, h = physical_size(sc)
    model = (sc.model() or sc.manufacturer() or "").strip()
    n = number(sc)
    base = f"Monitor {n}"
    if model:
        base += f"  {model}"
    return f"{base}  ({w} × {h})"


def by_key(k: str):
    for s in screens():
        if s.name() == k:
            return s
    return None


def main_screen(settings):
    return by_key(settings.main_screen) or QGuiApplication.primaryScreen()


def resolve(settings, k: str):
    """A monitor by its key, else the main monitor."""
    return by_key(k) or main_screen(settings)


class MonitorMap(QWidget):
    """Monitors drawn to scale. Click one to pick it."""
    clicked = Signal(str)

    def __init__(self, settings, accent: QColor, parent=None):
        super().__init__(parent)
        self.s = settings
        self.accent = QColor(accent)
        self.setMinimumHeight(170)
        self.setCursor(Qt.PointingHandCursor)
        self._rects: list[tuple[QRectF, object]] = []

    def _layout(self):
        scs = screens()
        if not scs:
            return []
        xs = [s.geometry().x() for s in scs] + [s.geometry().x() + s.geometry().width() for s in scs]
        ys = [s.geometry().y() for s in scs] + [s.geometry().y() + s.geometry().height() for s in scs]
        minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)
        area = QRectF(10, 10, self.width() - 20, self.height() - 20)
        scale = min(area.width() / max(1, maxx - minx), area.height() / max(1, maxy - miny))
        ox = area.x() + (area.width() - (maxx - minx) * scale) / 2
        oy = area.y() + (area.height() - (maxy - miny) * scale) / 2
        out = []
        for s in scs:
            g = s.geometry()
            r = QRectF(ox + (g.x() - minx) * scale + 3, oy + (g.y() - miny) * scale + 3,
                       g.width() * scale - 6, g.height() * scale - 6)
            out.append((r, s))
        return out

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        self._rects = self._layout()
        main = main_screen(self.s)
        lit = {main.name()}     # the Glowbeat window's monitor glows
        for r, s in self._rects:
            is_main = s.name() == main.name()
            if s.name() in lit:
                for i in range(4, 0, -1):
                    p.setPen(QPen(with_alpha(self.accent, 0.12 * (5 - i)), i * 2.0))
                    p.setBrush(Qt.NoBrush)
                    p.drawRoundedRect(r.adjusted(-i, -i, i, i), 8 + i, 8 + i)
            p.setPen(QPen(QColor(255, 255, 255, 200 if is_main else 70), 2.0 if is_main else 1.0))
            p.setBrush(QColor(255, 255, 255, 34 if is_main else 16))
            p.drawRoundedRect(r, 8, 8)
            p.setPen(QColor(255, 255, 255, 235))
            p.setFont(font(min(34, r.height() * 0.3), 600))
            p.drawText(QRectF(r.x(), r.y(), r.width(), r.height() * 0.62), Qt.AlignHCenter | Qt.AlignBottom,
                       str(number(s)))
            w, h = physical_size(s)
            p.setFont(font(11))
            p.setPen(QColor(255, 255, 255, 150))
            sub = f"{w} × {h}" + ("  ·  main" if is_main else "")
            p.drawText(QRectF(r.x() + 4, r.y() + r.height() * 0.66, r.width() - 8, 18),
                       Qt.AlignHCenter | Qt.AlignTop, sub)
        p.end()

    def mousePressEvent(self, e):
        for r, s in self._rects:
            if r.contains(e.position()):
                self.clicked.emit(s.name())
                return


class IdentifyOverlay(QWidget):
    """Big number on each monitor for a moment, like Windows' Identify button."""

    def __init__(self, sc, accent: QColor):
        super().__init__(None)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                            | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.n = number(sc)
        self.text = label(sc)
        self.accent = accent
        g = sc.geometry()
        self.setGeometry(g.x() + g.width() // 2 - 170, g.y() + g.height() // 2 - 150, 340, 300)
        QTimer.singleShot(2200, self.close)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor(12, 12, 18, 220))
        p.setPen(QPen(with_alpha(self.accent, 0.9), 3))
        p.drawRoundedRect(QRectF(4, 4, self.width() - 8, self.height() - 8), 28, 28)
        p.setPen(QColor(255, 255, 255))
        p.setFont(font(150, 700))
        p.drawText(QRectF(0, 0, self.width(), self.height() - 50), Qt.AlignCenter, str(self.n))
        p.setFont(font(14))
        p.setPen(QColor(255, 255, 255, 170))
        p.drawText(QRectF(10, self.height() - 70, self.width() - 20, 40), Qt.AlignCenter, self.text)
        p.end()
