"""Synced lyrics in the Glowbeat window, scrolling line by line like Apple Music (the Focus look)."""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetricsF, QImage, QLinearGradient, QPainter, QPainterPath
from PySide6.QtWidgets import QWidget

from .lyrics import Lyrics
from .ui_kit import T, blur_image, font, rgbf


def word_starts(words: list[str], t0: float, t1: float | None) -> list[float]:
    """When each word of a line starts, spread over the line by word length.

    Synced lyrics only time whole lines, so words are paced across most of the gap
    to the next line, never slower than a relaxed singing pace."""
    if not words:
        return []
    gap = (t1 - t0) if (t1 is not None and t1 > t0) else 3.0
    span = min(gap * 0.62, 0.2 * len(words) + 0.2)
    weights = [len(w) + 2 for w in words]
    total = float(sum(weights))
    out, acc = [], 0.0
    for w in weights:
        out.append(t0 + span * acc / total)
        acc += w
    return out


class FocusLine:
    """One lyric line: left aligned, wrapped, drawn once.

    Keeps a sharp white copy (words light up by drawing parts of it brighter), a soft
    shadow for legibility on any wallpaper, and a blurred copy for lines already sung.
    """

    def __init__(self, text: str, f, max_w: float, dpr: float):
        fm = QFontMetricsF(f)
        self.words = text.split()
        self.pad = f.pixelSize() * 0.4
        lh = fm.lineSpacing() * 1.02
        space = fm.horizontalAdvance(" ")
        self.word_rects: list[QRectF] = []
        x, y, widest = 0.0, 0.0, 0.0
        path = QPainterPath()
        for w in self.words:
            ww = fm.horizontalAdvance(w)
            if x > 0 and x + ww > max_w:
                x, y = 0.0, y + lh
            path.addText(QPointF(self.pad + x, self.pad + y + fm.ascent()), f, w)
            self.word_rects.append(QRectF(self.pad + x - 2, self.pad + y, ww + 4, lh))
            x += ww + space
            widest = max(widest, x - space)
        self.height = y + lh
        self.width = widest
        W, H = int((max_w + self.pad * 2) * dpr) + 2, int((self.height + self.pad * 2) * dpr) + 2

        def canvas():
            img = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
            img.setDevicePixelRatio(dpr)
            img.fill(Qt.transparent)
            return img

        def fill(color, dy=0.0):
            img = canvas()
            q = QPainter(img)
            q.setRenderHint(QPainter.Antialiasing)
            q.translate(0, dy)
            q.fillPath(path, color)
            q.end()
            return img

        self.sharp = fill(QColor(255, 255, 255))
        sh = blur_image(fill(QColor(0, 0, 0, 200), f.pixelSize() * 0.05), f.pixelSize() * 0.16 * dpr)
        sh.setDevicePixelRatio(dpr)
        self.shadow = sh
        soft = blur_image(self.sharp, f.pixelSize() * 0.07 * dpr)
        soft.setDevicePixelRatio(dpr)
        self.soft = soft
        self.size = QRectF(0, 0, W / dpr, H / dpr)


class LyricsView(QWidget):
    """The Lyrics view: a child of the Glowbeat window, see through, clicks pass to the window."""
    LEAD = 0.42           # a word lights up this much before it is sung, so it is lit on the beat
    SCROLL = 0.42         # seconds the lines take to move up one line
    ANCHOR = 0.36         # where the current line's top sits, as a share of the view's height
    COLUMN = 15.0         # the text column is at most this many font sizes wide

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.lyrics = Lyrics()
        self.idx = -1
        self.prev_idx = -1
        self.trans_start = 0.0
        self.font_px = 56
        self.accent = QColor(150, 120, 255)
        self.opacity = 0.0
        self.target_opacity = 0.0
        self.pos = 0.0
        self.pulse = 0.0
        self.message = ""                 # shown when there are no lyrics to show
        self._lines: dict[int, FocusLine] = {}
        self._last_state = None
        self._canvas: QImage | None = None

    # -- configuration ----------------------------------------------------
    def set_font_px(self, px: float) -> None:
        px = int(max(18, round(px)))
        if px != self.font_px:
            self.font_px = px
            self._lines = {}
            self.update()

    def resizeEvent(self, e):
        self._lines = {}
        self._canvas = None
        super().resizeEvent(e)

    def set_lyrics(self, lyrics: Lyrics) -> None:
        self.lyrics = lyrics or Lyrics()
        self.idx = -1
        self.prev_idx = -1
        self.trans_start = 0.0
        self._lines = {}
        self.update()

    def set_accent(self, rgb) -> None:
        c = rgbf(rgb)
        h, s, _v, _ = c.getHsvF()
        self.accent = QColor.fromHsvF(max(0.0, h), min(1.0, s * 0.9), 1.0)
        self.update()

    def set_message(self, text: str) -> None:
        if text != self.message:
            self.message = text
            self.update()

    def has_content(self) -> bool:
        return not self.lyrics.empty

    # -- layout ------------------------------------------------------------
    def column(self) -> QRectF:
        """Where the text goes: a column centered in the view."""
        w = min(self.width() - self.font_px * 0.8, self.font_px * self.COLUMN)
        return QRectF((self.width() - w) / 2, 0, w, self.height())

    def _font(self):
        return font(self.font_px, 700, display=True)

    def _line(self, i: int) -> FocusLine | None:
        if not (0 <= i < len(self.lyrics.lines)):
            return None
        text = self.lyrics.lines[i].strip()
        if not text:
            return None
        line = self._lines.get(i)
        if line is None:
            dpr = self.devicePixelRatioF() or 1.0
            line = FocusLine(text, self._font(), self.column().width(), dpr)
            self._lines[i] = line
            if len(self._lines) > 12:
                for k in sorted(self._lines, key=lambda k: abs(k - self.idx), reverse=True)[:4]:
                    self._lines.pop(k, None)
        return line

    # -- per frame -----------------------------------------------------
    def tick(self, pos: float, visible: bool, dt: float, pulse: float = 0.0) -> None:
        self.pos = pos
        self.pulse = pulse
        self.target_opacity = 1.0 if (visible and self.has_content()) else 0.0
        self.opacity += (self.target_opacity - self.opacity) * (1.0 - math.exp(-dt / 0.3))
        if self.opacity < 0.01 and self.target_opacity == 0.0:
            self.opacity = 0.0
        idx = self.lyrics.index_at(pos + self.LEAD) if self.has_content() else -1
        if idx != self.idx:
            self.prev_idx = self.idx
            self.idx = idx
            self.trans_start = time.monotonic()
        moving = self._moving(pos)
        dots = self._showing_dots()
        state = (self.idx, round(self.opacity, 2), moving, int(time.monotonic() * 30) if dots else 0)
        if moving or state != self._last_state:
            self._last_state = state
            self.update()

    def needs_frames(self) -> bool:
        return abs(self.opacity - self.target_opacity) > 0.01 or self._moving(self.pos) or self._showing_dots()

    def _moving(self, pos: float) -> bool:
        if time.monotonic() - self.trans_start < self.SCROLL + 0.05:
            return True
        line = self._lines.get(self.idx)
        if line is None or self.idx < 0:
            return False
        p = pos + self.LEAD
        t1 = self.lyrics.times[self.idx + 1] if self.idx + 1 < len(self.lyrics.times) else None
        return any(0.0 <= p - t <= 0.25 for t in word_starts(line.words, self.lyrics.times[self.idx], t1))

    def _showing_dots(self) -> bool:
        if not self.has_content() or self.opacity <= 0.01:
            return False
        if self.idx < 0:
            return self.lyrics.times[0] - self.pos > 2.0
        return not self.lyrics.lines[self.idx].strip()

    # -- painting ------------------------------------------------------
    def paintEvent(self, event) -> None:
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return
        if self.opacity <= 0.01 or not self.has_content():
            if self.message:
                p = QPainter(self)
                p.setRenderHint(QPainter.TextAntialiasing)
                p.setFont(font(max(15, self.font_px * 0.36), 500))
                p.setPen(T.SECONDARY)
                p.drawText(QRectF(0, 0, w, h * 0.8), Qt.AlignCenter | Qt.TextWordWrap, self.message)
                p.end()
            return
        # drawn on its own canvas first, so the soft top and bottom edges don't cut into the wallpaper
        dpr = self.devicePixelRatioF() or 1.0
        if self._canvas is None or self._canvas.width() != int(w * dpr) or self._canvas.height() != int(h * dpr):
            self._canvas = QImage(int(w * dpr), int(h * dpr), QImage.Format_ARGB32_Premultiplied)
            self._canvas.setDevicePixelRatio(dpr)
        self._canvas.fill(Qt.transparent)
        c = QPainter(self._canvas)
        c.setRenderHint(QPainter.Antialiasing, True)
        c.setRenderHint(QPainter.SmoothPixmapTransform, True)
        self._paint_focus(c, w, h)
        mask = QLinearGradient(0, 0, 0, h)
        mask.setColorAt(0.0, QColor(0, 0, 0, 0))
        mask.setColorAt(0.14, QColor(0, 0, 0, 255))
        mask.setColorAt(0.84, QColor(0, 0, 0, 255))
        mask.setColorAt(1.0, QColor(0, 0, 0, 0))
        c.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        c.fillRect(QRectF(0, 0, w, h), mask)
        c.end()
        p = QPainter(self)
        p.drawImage(QPointF(0, 0), self._canvas)
        p.end()

    def _paint_focus(self, p: QPainter, w: int, h: int) -> None:
        gap = self.font_px * 0.42
        since = time.monotonic() - self.trans_start if self.trans_start else 9.0
        t = min(1.0, since / self.SCROLL)
        e = 1 - (1 - t) ** 3
        x0 = self.column().x()
        anchor = h * self.ANCHOR
        cur = self.idx
        if cur < 0 or not self.lyrics.lines[cur].strip():
            p.setOpacity(self.opacity)
            if self._showing_dots():
                self._draw_dots(p, x0 + self.font_px * 0.9, anchor + self.font_px * 0.6)
            p.setOpacity(1.0)
            nxt = self._line(cur + 1) if cur + 1 < len(self.lyrics.lines) else None
            if nxt is not None:
                self._draw_line(p, nxt, x0, anchor + self.font_px * 1.6, 0.38, False)
            return
        # how far the lines still have to travel up after a line change
        shift = 0.0
        if self.prev_idx == cur - 1 and t < 1.0:
            prev = self._line(self.prev_idx)
            shift = ((prev.height if prev else 0.0) + gap) * (1 - e)
        line = self._line(cur)
        y = anchor + shift
        self._draw_current(p, line, x0, y)
        y += line.height + gap
        for k, a in ((1, 0.38), (2, 0.3), (3, 0.22), (4, 0.16)):
            nxt = self._line(cur + k)
            if nxt is None:
                continue
            if y > h:
                break
            self._draw_line(p, nxt, x0, y, a, False)
            y += nxt.height + gap
        # lines already sung, above, dimmed and soft
        y = anchor + shift
        for k, a in ((1, 0.22), (2, 0.12), (3, 0.06)):
            old = self._line(cur - k)
            if old is None:
                continue
            y -= old.height + gap
            if k == 1 and self.prev_idx == cur - 1 and t < 1.0:
                # the line that was just sung settles from bright to soft
                self._draw_line(p, old, x0, y, 1.0 * (1 - e) + a * e, e > 0.5)
            else:
                self._draw_line(p, old, x0, y, a, True)

    def _draw_line(self, p: QPainter, line: FocusLine, x: float, y: float, alpha: float, soft: bool) -> None:
        r = QRectF(x - line.pad, y - line.pad, line.size.width(), line.size.height())
        p.setOpacity(self.opacity * min(1.0, alpha * 1.6) * 0.5)
        p.drawImage(r, line.shadow)
        p.setOpacity(self.opacity * alpha)
        p.drawImage(r, line.soft if soft else line.sharp)
        p.setOpacity(1.0)

    def _draw_current(self, p: QPainter, line: FocusLine, x: float, y: float) -> None:
        """The line being sung: unsung words dim, each word brightens as it's sung."""
        r = QRectF(x - line.pad, y - line.pad, line.size.width(), line.size.height())
        p.setOpacity(self.opacity * 0.65)
        p.drawImage(r, line.shadow)
        p.setOpacity(self.opacity * 0.42)
        p.drawImage(r, line.sharp)
        t1 = self.lyrics.times[self.idx + 1] if self.idx + 1 < len(self.lyrics.times) else None
        starts = word_starts(line.words, self.lyrics.times[self.idx], t1)
        pos = self.pos + self.LEAD
        for k, wr in enumerate(line.word_rects):
            a = (pos - starts[k]) / 0.2
            if a <= 0:
                continue
            p.save()
            p.setClipRect(QRectF(r.x() + wr.x(), r.y() + wr.y(), wr.width(), wr.height()))
            # drawn over the dim copy, opacity a takes the word from 0.42 to full white
            p.setOpacity(self.opacity * min(1.0, a))
            p.drawImage(r, line.sharp)
            p.restore()
        p.setOpacity(1.0)

    def _draw_dots(self, p: QPainter, cx: float, cy: float) -> None:
        r = self.font_px * 0.16
        gap = r * 3.2
        now = time.monotonic()
        for k in range(3):
            phase = (now * 1.4 - k * 0.22) % 1.0
            a = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(phase * 2 * math.pi))
            s = 0.85 + 0.25 * a
            c = QColor(255, 255, 255)
            c.setAlphaF(a * self.opacity)
            p.setPen(Qt.NoPen)
            p.setBrush(c)
            p.drawEllipse(QPointF(cx + (k - 1) * gap, cy), r * s, r * s)
