"""The Glowbeat window: one full screen app window, drawn to the Glowbeat design system (see ui_kit).

Layers, back to front:
  the moving wallpaper (the window's own background),
  the big area, which shows the Albums view (a cover flow) or the Lyrics view (Focus lyrics),
  the queue panel fixed to the left (Up Next and History) and the Now Playing panel centered
  near the bottom, both glass over the wallpaper,
  the edge light along the window's edges, on top of everything and never in the way of clicks.
"""
from __future__ import annotations

import math
import os
import time

import numpy as np
from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QUrl, Signal
from PySide6.QtGui import (
    QColor, QDesktopServices, QFontMetricsF, QIcon, QImage, QLinearGradient, QPainter, QPainterPath, QPen,
    QPolygonF, QTransform,
)
from PySide6.QtWidgets import QToolTip, QWidget

from . import APP_NAME
from .glow import ScreenGlow
from .lyrics_view import LyricsView
from .ui_kit import T, cover_crop, font, paint_art, paint_glass, rounded_path, scene_backdrop

EDGE = 28                 # space between the window's edges and the panels
SHADOW = 34               # room around a glass panel for its shadow
NP_W, NP_H = 880, 124     # the Now Playing panel
NP_MIN_W = 720            # narrower and the view switch would reach the transport buttons
QUEUE_W = 348             # the queue panel
Q_TOP, Q_ROW_H = 96, 58   # where the queue's rows start, and their height


def fmt_time(sec: float | None) -> str:
    if sec is None or sec < 0 or math.isnan(sec):
        return "0:00"
    sec = int(sec)
    return f"{sec // 60}:{sec % 60:02d}"


# ---------------------------------------------------------------------- symbols
# Simple outline symbols with one consistent stroke, filled where they show a state.
def _pen(color: QColor, size: float) -> QPen:
    return QPen(color, max(1.3, size * 0.085), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)


def play_icon(p: QPainter, c: QPointF, size: float, color: QColor) -> None:
    path = QPainterPath()
    path.moveTo(c.x() - size * 0.3, c.y() - size * 0.4)
    path.lineTo(c.x() + size * 0.42, c.y())
    path.lineTo(c.x() - size * 0.3, c.y() + size * 0.4)
    path.closeSubpath()
    p.setPen(QPen(color, size * 0.06, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(color)
    p.drawPath(path)


def pause_icon(p: QPainter, c: QPointF, size: float, color: QColor) -> None:
    w, h = size * 0.22, size * 0.78
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    p.drawRoundedRect(QRectF(c.x() - w * 1.35, c.y() - h / 2, w, h), w * 0.35, w * 0.35)
    p.drawRoundedRect(QRectF(c.x() + w * 0.35, c.y() - h / 2, w, h), w * 0.35, w * 0.35)


def skip_icon(p: QPainter, c: QPointF, size: float, color: QColor, forward: bool) -> None:
    s = 1 if forward else -1
    p.setPen(QPen(color, size * 0.05, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(color)
    for k in (0, 1):
        path = QPainterPath()
        x0 = c.x() + s * (-size * 0.46 + k * size * 0.44)
        path.moveTo(x0, c.y() - size * 0.32)
        path.lineTo(x0 + s * size * 0.46, c.y())
        path.lineTo(x0, c.y() + size * 0.32)
        path.closeSubpath()
        p.drawPath(path)


def list_icon(p: QPainter, c: QPointF, size: float, color: QColor, filled: bool) -> None:
    """The queue: three rows with dots, the symbol people know from music apps."""
    p.setPen(_pen(color, size))
    for k in (-1, 0, 1):
        y = c.y() + k * size * 0.28
        p.drawLine(QPointF(c.x() - size * 0.12, y), QPointF(c.x() + size * 0.42, y))
        p.save()
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawEllipse(QPointF(c.x() - size * 0.36, y), size * 0.07, size * 0.07)
        p.restore()
    if filled:
        p.save()
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(QRectF(c.x() - size * 0.5, c.y() + size * 0.46, size, size * 0.08), 1, 1)
        p.restore()


def refresh_icon(p: QPainter, c: QPointF, size: float, color: QColor) -> None:
    r = size * 0.36
    p.setPen(_pen(color, size))
    p.setBrush(Qt.NoBrush)
    p.drawArc(QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), 70 * 16, 290 * 16)
    tip = QPointF(c.x() + r * 0.34, c.y() - r * 0.94)
    p.drawLine(tip, QPointF(tip.x() - size * 0.16, tip.y() - size * 0.12))
    p.drawLine(tip, QPointF(tip.x() - size * 0.12, tip.y() + size * 0.16))


def note_icon(p: QPainter, c: QPointF, size: float, color: QColor) -> None:
    """A music note, for a cover that hasn't arrived yet."""
    p.save()
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    head = QPointF(c.x() - size * 0.14, c.y() + size * 0.22)
    p.drawEllipse(head, size * 0.17, size * 0.13)
    stem_x = head.x() + size * 0.15
    p.drawRect(QRectF(stem_x - size * 0.035, c.y() - size * 0.34, size * 0.07, size * 0.56))
    flag = QPainterPath()
    flag.moveTo(stem_x, c.y() - size * 0.34)
    flag.cubicTo(stem_x + size * 0.12, c.y() - size * 0.26, stem_x + size * 0.3, c.y() - size * 0.2,
                 stem_x + size * 0.22, c.y() - size * 0.02)
    flag.cubicTo(stem_x + size * 0.2, c.y() - size * 0.14, stem_x + size * 0.08, c.y() - size * 0.18,
                 stem_x, c.y() - size * 0.2)
    flag.closeSubpath()
    p.drawPath(flag)
    p.restore()


def now_playing_bars(p: QPainter, base: QPointF, color: QColor, t: float, playing: bool, energy: float) -> None:
    """Four short bars that move with the music while it plays, still when paused."""
    p.setPen(Qt.NoPen)
    p.setBrush(color)
    for k in range(4):
        if playing:
            a = 0.5 + 0.5 * math.sin(t * (4.1 + k * 1.3) + k * 1.7)
            h = 3 + 10 * a * (0.55 + 0.45 * min(1.0, energy))
        else:
            h = 3
        p.drawRoundedRect(QRectF(base.x() + k * 4.5, base.y() - h, 2.6, h), 1.3, 1.3)


def label(p: QPainter, r: QRectF, text: str, f, color: QColor, align=Qt.AlignLeft | Qt.AlignVCenter) -> None:
    p.setFont(f)
    p.setPen(color)
    p.drawText(r, align, QFontMetricsF(f).elidedText(text or "", Qt.ElideRight, max(1.0, r.width())))


def cover_or_placeholder(p: QPainter, r: QRectF, img: QImage | None, radius: float, shadow: bool = False) -> None:
    """A cover, or a quiet placeholder with a music note until the cover arrives."""
    if img is not None and not img.isNull():
        paint_art(p, r, img, radius, shadow=shadow)
        return
    paint_art(p, r, None, radius, shadow=shadow, placeholder=QColor(72, 72, 80))
    note_icon(p, r.center(), r.width() * 0.5, QColor(255, 255, 255, 120))


HOVER_FILL = QColor(255, 255, 255, 26)


# ---------------------------------------------------------------------- base for the panels
class _Panel(QWidget):
    """A glass panel inside the window. Records clickable areas while it paints."""

    def __init__(self, win: "MainWindow"):
        super().__init__(win)
        self.win = win
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.hover = ""
        self._hits: list[tuple[str, QRectF]] = []

    def content_rect(self) -> QRectF:
        return QRectF(SHADOW, SHADOW, self.width() - SHADOW * 2, self.height() - SHADOW * 2)

    def tips(self, name: str) -> str:
        return ""

    def hit(self, pos: QPointF) -> str:
        for name, r in reversed(self._hits):
            if r.contains(pos):
                return name
        return ""

    def mouseMoveEvent(self, e):
        h = self.hit(e.position())
        if h != self.hover:
            self.hover = h
            self.setCursor(Qt.PointingHandCursor if h else Qt.ArrowCursor)
            tip = self.tips(h)
            if tip:
                QToolTip.showText(e.globalPosition().toPoint(), tip, self)
            else:
                QToolTip.hideText()
            self.update()

    def leaveEvent(self, e):
        if self.hover:
            self.hover = ""
            self.update()

    def mousePressEvent(self, e):
        if not self.content_rect().contains(e.position()):
            e.ignore()       # the shadow around the panel isn't part of it
            return
        if e.button() == Qt.LeftButton:
            self.clicked(self.hit(e.position()), e)

    def clicked(self, name: str, e) -> None:
        pass

    def paint_panel(self, p: QPainter) -> QRectF:
        r = self.content_rect()
        paint_glass(p, r, T.R_PANEL, self.win.backdrop(self, r), self.win.accent, tint_alpha=0.52)
        return r


# ---------------------------------------------------------------------- Now Playing
class NowPlayingPanel(_Panel):
    TIPS = {
        "prev": "Previous", "playpause": "Play or pause", "next": "Next",
        "view:albums": "Albums", "view:lyrics": "Lyrics", "queue": "Show or hide the queue",
    }

    def tips(self, name: str) -> str:
        if name == "app":
            n = self.win.service_name
            return "Open your music app" if n == "Any music app" else f"Open {n}"
        return self.TIPS.get(name, "")

    def paintEvent(self, e):
        w = self.win
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setRenderHint(QPainter.TextAntialiasing)
        self._hits = []
        r = self.paint_panel(p)
        pad = 18
        # artwork
        art = QRectF(r.x() + pad, r.y() + pad, r.height() - pad * 2, r.height() - pad * 2)
        paint_art(p, art, w.thumb, T.R_INNER, shadow=False, placeholder=w.accent)
        self._hits.append(("app", art))
        # transport, centered in the panel
        cx, cy = r.center().x(), r.y() + 42
        for name, dx, size in (("prev", -54, 20), ("playpause", 0, 28), ("next", 54, 20)):
            c = QPointF(cx + dx, cy)
            hit = QRectF(c.x() - 21, c.y() - 21, 42, 42)
            self._hits.append((name, hit))
            if self.hover == name:
                p.setPen(Qt.NoPen)
                p.setBrush(HOVER_FILL)
                p.drawEllipse(hit)
            if name == "playpause":
                if w.playing:
                    pause_icon(p, c, size, T.LABEL)
                else:
                    play_icon(p, c + QPointF(1.5, 0), size, T.LABEL)
            else:
                skip_icon(p, c, size, T.LABEL, name == "next")
        # song and artist, left aligned beside the artwork
        tx = art.right() + 16
        tw = max(40.0, (cx - 84) - tx)
        label(p, QRectF(tx, cy - 22, tw, 22), w.title or "Not playing", font(16, 600), T.LABEL)
        sub = " — ".join(x for x in (w.artist, w.album) if x)
        label(p, QRectF(tx, cy + 1, tw, 19), sub, font(13.5, 400), T.SECONDARY)
        # the view switch and the queue button on the right
        right = r.right() - pad
        qb = QRectF(right - 36, cy - 18, 36, 36)
        self._hits.append(("queue", qb))
        if self.hover == "queue" or w.queue_shown:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 46 if w.queue_shown else 26))
            p.drawRoundedRect(qb, T.R_CONTROL, T.R_CONTROL)
        list_icon(p, qb.center(), 17, T.LABEL if (w.queue_shown or self.hover == "queue") else T.SECONDARY, False)
        seg = QRectF(qb.x() - 12 - 168, cy - 15, 168, 30)
        p.setPen(Qt.NoPen)
        p.setBrush(T.FILL3)
        p.drawRoundedRect(seg, 9, 9)
        half = seg.width() / 2
        for k, (view, text) in enumerate((("albums", "Albums"), ("lyrics", "Lyrics"))):
            b = QRectF(seg.x() + k * half + 2, seg.y() + 2, half - 4, seg.height() - 4)
            self._hits.append((f"view:{view}", b))
            on = view == w.view
            if on:
                p.setBrush(QColor(255, 255, 255, 52))
                p.drawRoundedRect(b, 7, 7)
            elif self.hover == f"view:{view}":
                p.setBrush(QColor(255, 255, 255, 18))
                p.drawRoundedRect(b, 7, 7)
            label(p, b, text, font(12.5, 600 if on else 500), T.LABEL if on else T.SECONDARY, Qt.AlignCenter)
        # progress with times
        y = r.bottom() - 26
        x0, x1 = tx + 44, r.right() - pad - 52
        frac = 0.0
        if w.duration and w.duration > 0:
            frac = max(0.0, min(1.0, w.position / w.duration))
        p.setPen(Qt.NoPen)
        p.setBrush(T.FILL)
        p.drawRoundedRect(QRectF(x0, y - 2, x1 - x0, 4), 2, 2)
        if frac > 0:
            p.setBrush(T.LABEL)
            p.drawRoundedRect(QRectF(x0, y - 2, (x1 - x0) * frac, 4), 2, 2)
        f = font(11.5, 500)
        label(p, QRectF(tx, y - 9, 38, 18), fmt_time(w.position), f, T.TERTIARY, Qt.AlignRight | Qt.AlignVCenter)
        remaining = "-" + fmt_time(max(0.0, (w.duration or 0) - w.position)) if w.duration else ""
        label(p, QRectF(x1 + 8, y - 9, 48, 18), remaining, f, T.TERTIARY)
        p.end()

    def clicked(self, name: str, e) -> None:
        w = self.win
        if name in ("playpause", "prev", "next"):
            w.command.emit(name)
        elif name == "app":
            w.command.emit("open_app")
        elif name.startswith("view:"):
            w.set_view(name[5:], user=True)
        elif name == "queue":
            w.set_queue_shown(not w.queue_shown, user=True)


# ---------------------------------------------------------------------- the queue
class QueuePanel(_Panel):
    def __init__(self, win):
        super().__init__(win)
        self.mode = "next"
        self.scroll = 0.0
        self._eq_t = 0.0

    def tips(self, name: str) -> str:
        if name.startswith("row:"):
            return "Play this song" if self.mode == "next" else "Play this again"
        return {"refresh": "Check the queue again", "tab:next": "Up Next", "tab:recent": "History"}.get(name, "")

    def rows(self) -> list:
        return self.win.queue[self.mode][0]

    def paintEvent(self, e):
        w = self.win
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setRenderHint(QPainter.TextAntialiasing)
        self._hits = []
        r = self.paint_panel(p)
        p.save()
        p.translate(r.topLeft())
        W, H = r.width(), r.height()
        pad = T.PAD + 6
        items, sub = w.queue[self.mode]
        label(p, QRectF(pad, 16, W - pad * 2 - 34, 26), "Queue", font(20, 700), T.LABEL)
        sub = sub or ("Up next" if self.mode == "next" else "Played before")
        label(p, QRectF(pad, 42, W - pad * 2 - 34, 18), sub, font(12.5, 400), T.SECONDARY)
        rr = QRectF(W - pad - 28, 20, 28, 28)
        self._hits.append(("refresh", rr.translated(r.topLeft())))
        if self.hover == "refresh":
            p.setPen(Qt.NoPen)
            p.setBrush(HOVER_FILL)
            p.drawEllipse(rr)
        refresh_icon(p, rr.center(), 16, T.LABEL if self.hover == "refresh" else T.SECONDARY)

        # Up Next / History, a segmented control
        seg = QRectF(pad, 66, W - pad * 2, 28)
        p.setPen(Qt.NoPen)
        p.setBrush(T.FILL3)
        p.drawRoundedRect(seg, 8, 8)
        half = seg.width() / 2
        for k, (mode, text) in enumerate((("next", "Up Next"), ("recent", "History"))):
            b = QRectF(seg.x() + k * half + 2, seg.y() + 2, half - 4, seg.height() - 4)
            self._hits.append((f"tab:{mode}", b.translated(r.topLeft())))
            if mode == self.mode:
                p.setBrush(QColor(255, 255, 255, 50))
                p.drawRoundedRect(b, 6, 6)
            label(p, b, text, font(12.5, 600 if mode == self.mode else 500),
                  T.LABEL if mode == self.mode else T.SECONDARY, Qt.AlignCenter)

        # the song playing now, then the list
        top = Q_TOP + 12
        cur = QRectF(8, top, W - 16, Q_ROW_H)
        p.setPen(Qt.NoPen)
        p.setBrush(T.FILL4)
        p.drawRoundedRect(cur, T.R_INNER, T.R_INNER)
        self._row(p, cur, w.thumb, w.title or "Not playing", w.artist, cover=True)
        now_playing_bars(p, QPointF(cur.right() - 30, cur.center().y() + 7), w.lit(), self._eq_t, w.playing, w.energy)
        list_top = top + Q_ROW_H + 6
        p.save()
        p.setClipRect(QRectF(0, list_top, W, H - list_top - 8))
        if not items:
            default = ("Click refresh to bring in Apple Music's Playing Next." if w.service_name == "Apple Music"
                       else "Songs show up here when you play an album in order.")
            msg = (w.empty_next or default) if self.mode == "next" else "Songs you play show up here."
            p.setFont(font(13, 400))
            p.setPen(T.TERTIARY)
            p.drawText(QRectF(pad, list_top + 10, W - pad * 2, 60), Qt.AlignLeft | Qt.TextWordWrap, msg)
        max_scroll = max(0.0, len(items) * Q_ROW_H - (H - list_top - 8))
        self.scroll = max(0.0, min(self.scroll, max_scroll))
        for k, it in enumerate(items):
            y = list_top + k * Q_ROW_H - self.scroll
            if y > H or y + Q_ROW_H < list_top:
                continue
            row = QRectF(8, y, W - 16, Q_ROW_H)
            name = f"row:{k}"
            vis = row.intersected(QRectF(0, list_top, W, H - list_top - 8))
            self._hits.append((name, vis.translated(r.topLeft())))
            if self.hover == name:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(255, 255, 255, 16))
                p.drawRoundedRect(row, T.R_INNER, T.R_INNER)
            self._row(p, row, w.art_for(it.art_url), it.title, it.artist)
        p.restore()
        # soft edge where the list runs out of room
        if max_scroll > self.scroll + 1:
            fade = QLinearGradient(0, H - 44, 0, H)
            fade.setColorAt(0, QColor(20, 20, 24, 0))
            fade.setColorAt(1, QColor(20, 20, 24, 150))
            p.setClipPath(rounded_path(QRectF(0, 0, W, H), T.R_PANEL))
            p.fillRect(QRectF(0, H - 44, W, 44), fade)
        p.restore()
        p.end()

    def _row(self, p: QPainter, row: QRectF, img: QImage | None, title: str, artist: str, cover: bool = False):
        th = QRectF(row.x() + 9, row.center().y() - 20, 40, 40)
        if cover:
            paint_art(p, th, img, T.R_THUMB, shadow=False, placeholder=self.win.accent)
        else:
            cover_or_placeholder(p, th, img, T.R_THUMB)
        tx = th.right() + 12
        tw = row.right() - tx - 42
        label(p, QRectF(tx, row.center().y() - 19, tw, 19), title, font(14, 500), T.LABEL)
        label(p, QRectF(tx, row.center().y() + 1, tw, 17), artist, font(12.5, 400), T.SECONDARY)

    def clicked(self, name: str, e) -> None:
        if name == "refresh":
            self.win.queue_refresh.emit()
        elif name.startswith("tab:"):
            mode = name[4:]
            if mode != self.mode:
                self.mode = mode
                self.scroll = 0.0
                self.update()
                if mode == "next" and not self.win.queue["next"][0]:
                    self.win.queue_refresh.emit()   # an empty Up Next asks Apple Music again
        elif name.startswith("row:"):
            self.win.queue_play.emit(self.mode, int(name[4:]))

    def wheelEvent(self, e):
        self.scroll -= e.angleDelta().y() / 120.0 * Q_ROW_H
        self.update()


# ---------------------------------------------------------------------- Albums
class AlbumFlow(QWidget):
    """The artist's albums in a cover flow. Only the one in the middle carries its name."""

    def __init__(self, win: "MainWindow"):
        super().__init__(win)
        self.win = win
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.albums: list = []
        self.album_art: dict[int, QImage] = {}
        self._art_cache: dict[int, QImage] = {}
        self.current_index = 0
        self.pos = 0.0
        self.target = 0.0
        self.hover = -1
        self._cards: list[tuple[int, QPolygonF]] = []

    def art_size(self) -> float:
        return float(max(120.0, min(self.height() * 0.56, self.width() * 0.3, 460.0)))

    def set_albums(self, albums: list, current: int = -1) -> None:
        self.albums = list(albums or [])
        cur = current
        if cur < 0:
            from .catalog import current_album_index
            cur = max(0, current_album_index(self.albums, self.win.album))
        self.current_index = cur
        self.album_art = {}
        self._art_cache = {}
        self.pos = self.target = float(cur)
        self.update()

    def clear(self) -> None:
        self.set_albums([], 0)

    def set_album_art(self, index: int, img: QImage) -> None:
        self.album_art[index] = img
        self._art_cache.pop(index, None)
        self.update()

    def cover_changed(self) -> None:
        self._art_cache.pop(self.current_index, None)
        self.update()

    def resizeEvent(self, e):
        self._art_cache = {}
        super().resizeEvent(e)

    def entries(self) -> list:
        return self.albums if self.albums else [None]

    def entry_text(self, i: int) -> tuple[str, str]:
        if not self.albums:
            return (self.win.album or self.win.title or "Not playing", self.win.artist or "")
        a = self.albums[i]
        low = a.title.lower()
        kind = "Single" if "single" in low else ("EP" if " - ep" in low else "Album")
        title = a.title.replace(" - Single", "").replace(" - EP", "")
        return title, " · ".join(x for x in (str(a.year or ""), kind) if x)

    def entry_art(self, i: int) -> QImage | None:
        img = self._art_cache.get(i)
        if img is not None:
            return img
        src = self.album_art.get(i)
        if src is None and i == self.current_index:
            src = self.win.cover
        if src is None:
            return None
        px = int(self.art_size() * (self.devicePixelRatioF() or 1.0))
        img = cover_crop(src, px, px)
        self._art_cache[i] = img
        return img

    def step(self, delta: int) -> None:
        n = len(self.entries())
        self.target = float(min(n - 1, max(0, round(self.target) + delta)))
        self.win.wake()

    def moving(self) -> bool:
        return abs(self.target - self.pos) > 0.001

    def advance(self, dt: float) -> bool:
        if not self.moving():
            return False
        self.pos += (self.target - self.pos) * (1 - math.exp(-dt / 0.14))
        if abs(self.target - self.pos) < 0.002:
            self.pos = self.target
        self.update()
        return True

    EDGE_FADE = 120      # px over which the covers fade out at the left and right of the area

    def paintEvent(self, e):
        # drawn on its own canvas, so the outer covers can fade out instead of being cut off
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return
        dpr = self.devicePixelRatioF() or 1.0
        canvas = getattr(self, "_canvas", None)
        if canvas is None or canvas.width() != int(w * dpr) or canvas.height() != int(h * dpr):
            canvas = self._canvas = QImage(int(w * dpr), int(h * dpr), QImage.Format_ARGB32_Premultiplied)
            canvas.setDevicePixelRatio(dpr)
        canvas.fill(Qt.transparent)
        c = QPainter(canvas)
        self._paint_flow(c)
        fade = QLinearGradient(0, 0, w, 0)
        k = min(0.45, self.EDGE_FADE / w)
        fade.setColorAt(0.0, QColor(0, 0, 0, 0))
        fade.setColorAt(k, QColor(0, 0, 0, 255))
        fade.setColorAt(1 - k, QColor(0, 0, 0, 255))
        fade.setColorAt(1.0, QColor(0, 0, 0, 0))
        c.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        c.fillRect(QRectF(0, 0, w, h), fade)
        c.end()
        p = QPainter(self)
        p.drawImage(QPointF(0, 0), canvas)
        p.end()

    def _paint_flow(self, p: QPainter) -> None:
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setRenderHint(QPainter.TextAntialiasing)
        self._cards = []
        art = self.art_size()
        side = art * 0.78
        cx = self.width() / 2
        cy = self.height() * 0.44
        entries = self.entries()
        n = len(entries)
        order = sorted(range(n), key=lambda i: -abs(i - self.pos))
        for i in order:
            off = i - self.pos
            a = abs(off)
            if a > 3.6:
                continue
            sgn = 1 if off > 0 else -1
            near = min(1.0, a)
            x = cx + sgn * (near * art * 0.95 + max(0.0, a - 1.0) * art * 0.5)
            size = art + (side - art) * near
            t = QTransform()
            t.translate(x, cy)
            t.rotate(-sgn * near * 38, Qt.YAxis)
            rect = QRectF(-size / 2, -size / 2, size, size)
            p.setTransform(t)
            p.setOpacity(max(0.0, min(1.0, 3.6 - a)))
            paint_art(p, rect, self.entry_art(i), T.R_INNER * size / 132, shadow=a < 3.5,
                      placeholder=self.win.accent, dim=0.3 * near + 0.1 * max(0.0, a - 1.0))
            if self.hover == i and i != round(self.pos):
                p.setOpacity(1.0)
                p.fillPath(rounded_path(rect, T.R_INNER * size / 132), QColor(255, 255, 255, 18))
            p.setOpacity(1.0)
            self._cards.append((i, t.map(QPolygonF(rect))))
            p.resetTransform()
        self._cards.reverse()
        i = int(round(self.pos))
        if 0 <= i < n:
            title, sub = self.entry_text(i)
            y = cy + art / 2 + 24
            label(p, QRectF(cx - art * 1.2, y, art * 2.4, 30), title, font(22, 700), T.LABEL, Qt.AlignCenter)
            label(p, QRectF(cx - art * 1.2, y + 32, art * 2.4, 22), sub, font(15, 400), T.SECONDARY, Qt.AlignCenter)

    def card_at(self, pos: QPointF) -> int:
        for i, poly in self._cards:
            if poly.containsPoint(pos, Qt.OddEvenFill):
                return i
        return -1

    def album_url(self, i: int) -> str | None:
        if self.albums and 0 <= i < len(self.albums):
            return self.albums[i].url
        return None

    def mouseMoveEvent(self, e):
        i = self.card_at(e.position())
        if i != self.hover:
            self.hover = i
            middle = i == round(self.pos)
            clickable = i >= 0 and (not middle or bool(self.album_url(i)))
            self.setCursor(Qt.PointingHandCursor if clickable else Qt.ArrowCursor)
            if i >= 0 and middle and self.album_url(i):
                QToolTip.showText(e.globalPosition().toPoint(), "Open the album in Apple Music", self)
            else:
                QToolTip.hideText()
            self.update()

    def leaveEvent(self, e):
        self.hover = -1
        self.update()

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        i = self.card_at(e.position())
        if i < 0:
            e.ignore()
            return
        if i == round(self.pos):
            url = self.album_url(i)
            if url:
                QDesktopServices.openUrl(QUrl(url))
        else:
            self.target = float(i)
            self.win.wake()

    def wheelEvent(self, e):
        if len(self.entries()) > 1:
            self.step(-1 if e.angleDelta().y() > 0 else 1)


# ---------------------------------------------------------------------- first start
class ServicePicker(_Panel):
    """Which music app do you use? Shown once, the first time Glowbeat starts."""
    W, H = 640, 228        # title, hint and two rows of four, with the panel's padding all round
    COLS = 4

    def __init__(self, win):
        super().__init__(win)
        from . import services
        self.options = [(s.key, s.name) for s in services.SERVICES]
        self.current = "apple_music"

    def tips(self, name: str) -> str:
        return ""

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        self._hits = []
        r = self.paint_panel(p)
        pad = 28
        label(p, QRectF(r.x() + pad, r.y() + 24, r.width() - pad * 2, 30), "Which music app do you use?",
              font(22, 700), T.LABEL, Qt.AlignCenter)
        label(p, QRectF(r.x() + pad, r.y() + 56, r.width() - pad * 2, 20),
              "Glowbeat follows it. You can change this later in Settings.", font(13, 400), T.SECONDARY,
              Qt.AlignCenter)
        gap, top = 10, r.y() + 98
        bw = (r.width() - pad * 2 - gap * (self.COLS - 1)) / self.COLS
        bh = 44
        for i, (key, name) in enumerate(self.options):
            row, col = divmod(i, self.COLS)
            b = QRectF(r.x() + pad + col * (bw + gap), top + row * (bh + gap), bw, bh)
            self._hits.append((f"service:{key}", b))
            on = key == self.current
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 56 if on else (34 if self.hover == f"service:{key}" else 18)))
            p.drawRoundedRect(b, T.R_CONTROL + 2, T.R_CONTROL + 2)
            label(p, b.adjusted(8, 0, -8, 0), name, font(13.5, 600 if on else 500), T.LABEL, Qt.AlignCenter)
        p.end()

    def clicked(self, name: str, e) -> None:
        if name.startswith("service:"):
            self.win.service_chosen.emit(name[8:])


# ---------------------------------------------------------------------- edge light
class EdgeLight(QWidget):
    """The light along the window's edges, drawn over everything. Clicks pass through it."""

    def __init__(self, win: "MainWindow"):
        super().__init__(win)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.glow: ScreenGlow | None = None
        self._key = None
        self._imgs: list[tuple[QRectF, QImage, np.ndarray]] = []

    def configure(self, band: int, placement: str) -> None:
        key = (self.width(), self.height(), band)
        if self.width() < 40 or self.height() < 40:
            return
        if key != self._key or self.glow is None:
            self._key = key
            self.glow = ScreenGlow(self.width(), self.height(), band, placement)
        elif placement != getattr(self, "_placement", None):
            self.glow.apply_placement(placement)
        self._placement = placement

    def _repaint_strips(self) -> None:
        """Only the bands along the edges change, so only they are repainted."""
        if self.glow is None:
            self.update()
            return
        for st in self.glow.strips:
            self.update(QRect(st.x, st.y, st.w, st.h))

    def render(self, params, lut) -> None:
        self._imgs = []
        if self.glow is None or params is None:
            self.update()
            return
        for st in self.glow.strips:
            if not st.active:
                continue
            buf = np.ascontiguousarray(self.glow.render_strip(st, params, lut)).copy()
            img = QImage(buf.data, st.lw, st.lh, st.lw * 4, QImage.Format_ARGB32_Premultiplied)
            self._imgs.append((QRectF(st.x, st.y, st.w, st.h), img, buf))
        self._repaint_strips()

    def clear(self) -> None:
        if self._imgs:
            self._imgs = []
            self._repaint_strips()

    def showing(self) -> bool:
        return bool(self._imgs)

    def paintEvent(self, e):
        if not self._imgs:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        for r, img, _buf in self._imgs:
            p.drawImage(r, img)
        p.end()


# ---------------------------------------------------------------------- the window
class MainWindow(QWidget):
    command = Signal(str)               # playpause | next | prev | open_app
    queue_play = Signal(str, int)       # "next" or "recent", row index
    queue_refresh = Signal()
    want_art = Signal(str)              # a cover the queue would like to show
    view_changed = Signal(str)          # albums | lyrics, picked by you
    queue_shown_changed = Signal(bool)  # picked by you
    closed = Signal()
    wake_requested = Signal()
    resized = Signal()
    service_chosen = Signal(str)        # picked in the first start picker

    def __init__(self, view: str = "albums", queue_shown: bool = True, icon: QIcon | None = None):
        super().__init__(None)
        self.setWindowTitle(APP_NAME)
        if icon is not None:
            self.setWindowIcon(icon)
        self.setAttribute(Qt.WA_OpaquePaintEvent, True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(EDGE * 3 + QUEUE_W + NP_MIN_W, 680)   # the queue and Now Playing always fit side by side
        self.view = view
        self.queue_shown = queue_shown
        self.title, self.artist, self.album = "", "", ""
        self.cover: QImage | None = None
        self.thumb: QImage | None = None
        self.playing = False
        self.position = 0.0
        self.duration: float | None = None
        self.energy = 0.0
        self.accent = QColor(150, 120, 255)
        self.queue = {"next": ([], ""), "recent": ([], "")}
        self.empty_next = ""
        self.thumbs: dict[str, QImage] = {}
        self._asked_art: set[str] = set()
        self.scene: QImage | None = None        # the wallpaper's latest frame
        self._scene_for_glass: QImage | None = None
        self._glass_at = 0.0
        self._backdrops: dict = {}
        self._stretched: QImage | None = None   # the wallpaper at window size, made once per frame

        self.albums = AlbumFlow(self)
        self.lyrics = LyricsView(self)
        self.service_name = "Apple Music"
        self.queue_panel = QueuePanel(self)
        self.now_playing = NowPlayingPanel(self)
        self.picker = ServicePicker(self)
        self.picker.hide()
        self.light = EdgeLight(self)
        self._apply_view()
        self.layout_children()

    # ------------------------------------------------------------------ geometry
    def np_rect(self) -> QRect:
        """The Now Playing panel, centered near the bottom, in window coordinates (without its shadow room)."""
        W, H = self.width(), self.height()
        y = int(H - EDGE - 12 - NP_H)
        if not self.queue_shown:
            w = max(NP_MIN_W, min(NP_W, W - 2 * EDGE))
            return QRect(int((W - w) / 2), y, int(w), NP_H)
        # stays centered on the screen, narrowing instead of sliding under the queue
        w = min(NP_W, W - 2 * (EDGE + QUEUE_W + EDGE))
        if w >= NP_MIN_W:
            return QRect(int((W - w) / 2), y, int(w), NP_H)
        # a small window has no room for both: center it in the space beside the queue
        left = EDGE + QUEUE_W + EDGE
        w = max(NP_MIN_W, min(NP_W, W - left - EDGE))
        return QRect(int(left + (W - left - EDGE - w) / 2), y, int(w), NP_H)

    def queue_rect(self) -> QRect:
        return QRect(EDGE, EDGE, QUEUE_W, self.height() - EDGE * 2)

    def area_rect(self) -> QRect:
        """The big area above the Now Playing panel, right of the queue when it shows."""
        left = EDGE + (QUEUE_W + EDGE if self.queue_shown else 0)
        top = EDGE + 8
        bottom = self.np_rect().y() - 24
        return QRect(left, top, max(10, self.width() - left - EDGE), max(10, bottom - top))

    def layout_children(self) -> None:
        npr = self.np_rect()
        self.now_playing.setGeometry(npr.adjusted(-SHADOW, -SHADOW, SHADOW, SHADOW))
        self.queue_panel.setGeometry(self.queue_rect().adjusted(-SHADOW, -SHADOW, SHADOW, SHADOW))
        self.queue_panel.setVisible(self.queue_shown)
        a = self.area_rect()
        self.albums.setGeometry(a)
        self.lyrics.setGeometry(a)
        pw, ph = ServicePicker.W, ServicePicker.H
        self.picker.setGeometry(QRect(int(a.center().x() - pw / 2), int(a.center().y() - ph / 2), pw, ph)
                                .adjusted(-SHADOW, -SHADOW, SHADOW, SHADOW))
        self.picker.raise_()
        self.light.setGeometry(self.rect())
        self.light.raise_()
        self._backdrops = {}
        self._stretched = None

    def show_service_picker(self, current: str) -> None:
        self.picker.current = current
        self.picker.show()
        self.picker.raise_()
        self.light.raise_()
        self.albums.setVisible(False)
        self.lyrics.setVisible(False)

    def hide_service_picker(self) -> None:
        self.picker.hide()
        self._apply_view()

    def resizeEvent(self, e):
        self.layout_children()
        super().resizeEvent(e)
        self.resized.emit()

    def changeEvent(self, e):
        super().changeEvent(e)
        self.wake()        # back from minimized, or full screen changed: draw again

    def showEvent(self, e):
        super().showEvent(e)
        self.wake()

    # ------------------------------------------------------------------ view and queue
    def _apply_view(self) -> None:
        picking = not self.picker.isHidden() if hasattr(self, "picker") else False
        self.albums.setVisible(self.view == "albums" and not picking)
        self.lyrics.setVisible(self.view == "lyrics" and not picking)

    def set_view(self, view: str, user: bool = False) -> None:
        if view not in ("albums", "lyrics") or view == self.view:
            return
        self.view = view
        self._apply_view()
        self.now_playing.update()
        if user:
            self.view_changed.emit(view)
        self.wake()

    def set_queue_shown(self, shown: bool, user: bool = False) -> None:
        if shown == self.queue_shown:
            return
        self.queue_shown = shown
        self.layout_children()
        self.update()
        if user:
            self.queue_shown_changed.emit(shown)

    # ------------------------------------------------------------------ state from the app
    def set_track(self, title: str, artist: str, album: str) -> None:
        self.title, self.artist, self.album = title, artist, album
        self.albums.clear()
        self.update()

    def set_cover(self, img: QImage | None) -> None:
        self.cover = img if (img is not None and not img.isNull()) else None
        self.thumb = cover_crop(self.cover, 192, 192) if self.cover is not None else None
        self.albums.cover_changed()
        self.update()

    def set_accent(self, c: QColor) -> None:
        self.accent = QColor(c)
        self.update()

    def set_queue(self, next_items: list, next_label: str, recent_items: list, recent_label: str = "Played before"):
        self.queue = {"next": (list(next_items), next_label), "recent": (list(recent_items), recent_label)}
        qp = self.queue_panel
        if not self.queue[qp.mode][0] and self.queue["recent" if qp.mode == "next" else "next"][0]:
            qp.mode = "recent" if qp.mode == "next" else "next"
        qp.update()

    def set_thumb(self, url: str, img: QImage) -> None:
        if img is not None and not img.isNull():
            self.thumbs[url] = cover_crop(img, 96, 96)
            if len(self.thumbs) > 160:
                for k in list(self.thumbs)[:50]:
                    self.thumbs.pop(k, None)
            self.queue_panel.update()

    def art_for(self, url: str | None) -> QImage | None:
        if not url:
            return None
        img = self.thumbs.get(url)
        if img is None and url not in self._asked_art:
            self._asked_art.add(url)
            self.want_art.emit(url)
        return img

    def lit(self) -> QColor:
        h = max(0.0, self.accent.hsvHueF())
        s = self.accent.hsvSaturationF()
        return QColor.fromHsvF(h, min(0.7, s), 1.0) if s > 0.2 else QColor(T.LABEL)

    def wake(self) -> None:
        self.wake_requested.emit()

    # ------------------------------------------------------------------ per frame
    def set_scene(self, frame: QImage | None) -> None:
        """A new wallpaper frame. The glass panels pick it up a few times a second."""
        self.scene = frame
        self._stretched = None
        now = time.monotonic()
        if self._scene_for_glass is None or now - self._glass_at > 0.25:
            self._glass_at = now
            self._scene_for_glass = frame
            self._backdrops = {}
        self.update()

    def tick(self, position: float, duration: float | None, playing: bool, energy: float, dt: float) -> bool:
        """Progress, the queue's little bars and the cover flow. Returns True while something moves."""
        changed = (int(position) != int(self.position) or duration != self.duration or playing != self.playing)
        self.position, self.duration, self.playing, self.energy = position, duration, playing, energy
        if changed:
            self.now_playing.update()
        moving = self.albums.advance(dt) if self.view == "albums" else False
        if playing and self.queue_shown:
            self.queue_panel._eq_t += dt
            self.queue_panel.update(QRect(int(self.queue_panel.width() - SHADOW - 50), int(SHADOW + Q_TOP),
                                          50, Q_ROW_H + 24))
        return moving

    def backdrop(self, panel: QWidget, r: QRectF) -> QImage | None:
        """The part of the wallpaper behind a panel, frosted."""
        k = (id(panel), int(r.width()), int(r.height()))
        img = self._backdrops.get(k)
        if img is None:
            scene = self._scene_for_glass
            if scene is None or scene.isNull() or self.width() <= 0:
                return None
            tl = panel.mapTo(self, r.topLeft().toPoint())
            sx, sy = scene.width() / self.width(), scene.height() / self.height()
            src = QRectF(tl.x() * sx, tl.y() * sy, r.width() * sx, r.height() * sy)
            img = scene_backdrop(scene, src, int(r.width()), int(r.height()))
            self._backdrops[k] = img
        return img

    # ------------------------------------------------------------------ painting
    def paintEvent(self, e):
        p = QPainter(self)
        if self.scene is None or self.scene.isNull():
            g = QLinearGradient(0, 0, 0, self.height())
            g.setColorAt(0, QColor(24, 22, 32))
            g.setColorAt(1, QColor(8, 8, 12))
            p.fillRect(self.rect(), g)
        else:
            if self._stretched is None or self._stretched.size() != self.size():
                self._stretched = self.scene.scaled(self.width(), self.height(), Qt.IgnoreAspectRatio,
                                                    Qt.SmoothTransformation)
            p.drawImage(e.rect(), self._stretched, e.rect())
        p.end()

    # ------------------------------------------------------------------ keys and closing
    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key_F11:
            self.toggle_full_screen()
        elif k == Qt.Key_Escape:
            if self.isFullScreen():
                self.showNormal()
        elif k == Qt.Key_Space:
            self.command.emit("playpause")
        elif k in (Qt.Key_Left, Qt.Key_Right) and self.view == "albums":
            self.albums.step(-1 if k == Qt.Key_Left else 1)
        else:
            super().keyPressEvent(e)

    def toggle_full_screen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def closeEvent(self, e):
        self.closed.emit()
        super().closeEvent(e)


def app_icon() -> QIcon | None:
    """Glowbeat's icon from glowbeat.ico next to the app, when it is there."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(here, "glowbeat.ico")
    if os.path.exists(path):
        icon = QIcon(path)
        if not icon.isNull():
            return icon
    return None
