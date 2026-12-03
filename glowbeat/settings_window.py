"""The settings window: dark glass, album colored, every change applies live."""
from __future__ import annotations

import math
import os
import time

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter
from PySide6.QtWidgets import (
    QButtonGroup, QColorDialog, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QSlider, QStackedWidget, QVBoxLayout, QWidget,
)

from . import APP_NAME, APP_VERSION, monitors
from .glow import FrameParams, ScreenGlow
from .settings import PLACEMENT_LABELS, PLACEMENTS, STYLE_LABELS, STYLES
from .ui_kit import (
    Segmented, T, Toggle, font, glass_backdrop, icon_font, make_round_pixmap, paint_glass, stylesheet,
)

MARGIN = 26
PAGES = [
    ("light", "", "Edge light"),
    ("lyrics", "", "Lyrics"),
    ("wallpaper", "", "Wallpaper"),
    ("stickers", "", "Stickers"),
    ("monitors", "", "Monitors"),
    ("general", "", "General"),
]


# System Settings style icon tiles: a colored rounded square with a simple white symbol
TILE_COLORS = {
    "light": QColor(255, 146, 48), "lyrics": QColor(255, 55, 95), "player": QColor(255, 66, 69),
    "wallpaper": QColor(0, 145, 255), "stickers": QColor(255, 204, 0), "monitors": QColor(0, 199, 190),
    "general": QColor(142, 142, 147),
}


def tile_icon(key: str, size: int = 22):
    """A colored icon tile like the ones in macOS System Settings."""
    import math as _m

    from PySide6.QtGui import QIcon, QPainterPath, QPen, QPixmap
    scale = 3
    s = size * scale
    pm = QPixmap(s, s)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    base = TILE_COLORS.get(key, QColor(142, 142, 147))
    g = QLinearGradient(0, 0, 0, s)
    g.setColorAt(0, base.lighter(118))
    g.setColorAt(1, base)
    p.setPen(Qt.NoPen)
    p.setBrush(g)
    p.drawRoundedRect(QRectF(0, 0, s, s), s * 0.24, s * 0.24)
    white = QColor(255, 255, 255)
    pen = QPen(white, s * 0.075, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    c = QPointF(s / 2, s / 2)
    if key == "light":        # a screen with light around it
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(s * 0.26, s * 0.3, s * 0.48, s * 0.36), s * 0.06, s * 0.06)
        p.setPen(QPen(QColor(255, 255, 255, 120), s * 0.05, Qt.SolidLine, Qt.RoundCap))
        p.drawRoundedRect(QRectF(s * 0.17, s * 0.21, s * 0.66, s * 0.54), s * 0.12, s * 0.12)
    elif key == "lyrics":     # a speech bubble
        path = QPainterPath()
        path.addRoundedRect(QRectF(s * 0.2, s * 0.24, s * 0.6, s * 0.42), s * 0.12, s * 0.12)
        tail = QPainterPath()
        tail.moveTo(s * 0.32, s * 0.62)
        tail.lineTo(s * 0.28, s * 0.8)
        tail.lineTo(s * 0.48, s * 0.64)
        p.setBrush(white)
        p.drawPath(path.united(tail))
    elif key == "player":     # play
        path = QPainterPath()
        path.moveTo(s * 0.37, s * 0.27)
        path.lineTo(s * 0.74, s * 0.5)
        path.lineTo(s * 0.37, s * 0.73)
        path.closeSubpath()
        p.setPen(QPen(white, s * 0.05, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(white)
        p.drawPath(path)
    elif key == "wallpaper":  # a picture of hills and a sun
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(s * 0.2, s * 0.26, s * 0.6, s * 0.48), s * 0.08, s * 0.08)
        hill = QPainterPath()
        hill.moveTo(s * 0.24, s * 0.68)
        hill.lineTo(s * 0.42, s * 0.48)
        hill.lineTo(s * 0.56, s * 0.62)
        hill.lineTo(s * 0.64, s * 0.54)
        hill.lineTo(s * 0.76, s * 0.68)
        p.setPen(Qt.NoPen)
        p.setBrush(white)
        p.drawPath(hill)
        p.drawEllipse(QPointF(s * 0.64, s * 0.38), s * 0.055, s * 0.055)
    elif key == "stickers":   # a star
        path = QPainterPath()
        for k in range(10):
            r = s * (0.3 if k % 2 == 0 else 0.13)
            a = -_m.pi / 2 + k * _m.pi / 5
            pt = QPointF(c.x() + r * _m.cos(a), c.y() + 0.02 * s + r * _m.sin(a))
            if k == 0:
                path.moveTo(pt)
            else:
                path.lineTo(pt)
        path.closeSubpath()
        p.setBrush(white)
        p.setPen(QPen(white, s * 0.04, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPath(path)
    elif key == "monitors":   # a display on a stand
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(s * 0.2, s * 0.24, s * 0.6, s * 0.4), s * 0.06, s * 0.06)
        p.drawLine(QPointF(s * 0.5, s * 0.64), QPointF(s * 0.5, s * 0.74))
        p.drawLine(QPointF(s * 0.38, s * 0.76), QPointF(s * 0.62, s * 0.76))
    else:                     # a gear
        p.setPen(Qt.NoPen)
        p.setBrush(white)
        p.drawEllipse(c, s * 0.24, s * 0.24)
        for k in range(8):
            p.save()
            p.translate(c)
            p.rotate(k * 45)
            p.drawRoundedRect(QRectF(-s * 0.06, -s * 0.33, s * 0.12, s * 0.12), s * 0.03, s * 0.03)
            p.restore()
        p.setBrush(base)
        p.drawEllipse(c, s * 0.1, s * 0.1)
    p.end()
    pm.setDevicePixelRatio(scale)
    return QIcon(pm)



class LightPreview(QWidget):
    """A small screen showing the light exactly as it will look, with a fake beat."""

    def __init__(self, ctl, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.setMinimumHeight(190)
        self._geo = None
        self._t0 = time.monotonic()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.update)
        self._timer.start(33)

    def paintEvent(self, e):
        s = self.ctl.s
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        w = min(self.width() - 8, int((self.height() - 8) * 16 / 9))
        h = int(w * 9 / 16)
        ox, oy = (self.width() - w) // 2, (self.height() - h) // 2
        screen = QRectF(ox, oy, w, h)
        g = QLinearGradient(screen.topLeft(), screen.bottomRight())
        g.setColorAt(0, QColor(30, 30, 42))
        g.setColorAt(1, QColor(12, 12, 18))
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawRoundedRect(screen, 10, 10)
        ratio = w / 1920.0
        thick = s.thickness * ratio * 2.2
        band = int(thick * 1.9 + 8)
        key = (w, h, band, s.placement)
        if self._geo is None or self._geo[0] != key:
            self._geo = (key, ScreenGlow(w, h, band, s.placement, grid=2))
        sg = self._geo[1]
        t = time.monotonic() - self._t0
        beat = (t % 0.5) / 0.5
        pulse = math.exp(-beat * 5.0) * (s.beat_reaction / 100.0)
        energy = 0.55 + 0.25 * math.sin(t * 0.8)
        react = s.beat_reaction / 100.0
        params = FrameParams(
            thickness=thick * (0.62 + 0.28 * energy + 0.5 * pulse), base_thickness=thick,
            intensity=(s.brightness / 100.0) * min(1.0, 0.55 + 0.3 * energy + 0.3 * pulse) if s.light_enabled else 0.0,
            phase=(t * (0.004 + 0.05 * s.drift_speed / 100.0) * 2) % 1.0, wave_phase=t * (0.15 + 1.1 * s.drift_speed / 100.0),
            energy=energy, pulse=pulse * react, bass=energy, time=t, style=s.style,
            color=getattr(self.ctl, "palette_color", 1.0), travel=t * 18.0)
        lut = self.ctl.current_lut()
        p.save()
        p.setClipRect(screen)
        for st in sg.strips:
            if not st.active:
                continue
            out = np.ascontiguousarray(sg.render_strip(st, params, lut))
            img = QImage(out.data, st.lw, st.lh, st.lw * 4, QImage.Format_ARGB32_Premultiplied)
            p.drawImage(QRectF(ox + st.x, oy + st.y, st.w, st.h), img)
        p.restore()
        p.setPen(QColor(255, 255, 255, 40))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(screen, 10, 10)
        p.end()


class SettingsWindow(QWidget):
    def __init__(self, ctl):
        super().__init__(None)
        self.ctl = ctl
        self.s = ctl.s
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowTitle(f"{APP_NAME} settings")
        self.resize(900 + MARGIN * 2, 640 + MARGIN * 2)
        self._drag = None
        self._backdrop = None
        self._toggles: list[Toggle] = []
        self.accent = QColor.fromRgbF(*ctl.accent)
        self.setStyleSheet(stylesheet(self.accent))

        outer = QHBoxLayout(self)
        outer.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        outer.setSpacing(0)

        # ---- sidebar
        side = QWidget()
        side.setFixedWidth(220)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(18, 24, 14, 18)
        sl.setSpacing(2)
        brand = QLabel(APP_NAME)
        brand.setFont(font(17, 700))
        sl.addWidget(brand)
        sl.addSpacing(12)
        self.nav = QButtonGroup(self)
        self.stack = QStackedWidget()
        for i, (key, glyph, title) in enumerate(PAGES):
            b = QPushButton(f"  {title}")
            b.setObjectName("nav")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setIcon(tile_icon(key))
            from PySide6.QtCore import QSize
            b.setIconSize(QSize(22, 22))
            self.nav.addButton(b, i)
            sl.addWidget(b)
        self.nav.idClicked.connect(self.stack.setCurrentIndex)
        sl.addStretch(1)
        self.now = QLabel("")
        self.now.setObjectName("hint")
        self.now.setWordWrap(True)
        sl.addWidget(self.now)
        outer.addWidget(side)

        # ---- pages
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(10, 12, 12, 12)
        top = QHBoxLayout()
        top.addStretch(1)
        close = QPushButton("✕")
        close.setObjectName("close")
        close.setCursor(Qt.PointingHandCursor)
        close.clicked.connect(self.close)
        top.addWidget(close)
        rl.addLayout(top)
        rl.addWidget(self.stack, 1)
        outer.addWidget(right, 1)

        builders = {
            "light": self._page_light, "lyrics": self._page_lyrics,
            "wallpaper": self._page_wallpaper, "stickers": self._page_stickers, "monitors": self._page_monitors,
            "general": self._page_general,
        }
        for key, _g, title in PAGES:
            page = QWidget()
            pl = QVBoxLayout(page)
            pl.setContentsMargins(14, 0, 18, 16)
            pl.setSpacing(12)
            h = QLabel(title)
            h.setObjectName("title")
            pl.addWidget(h)
            builders[key](pl)
            pl.addStretch(1)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
            scroll.setWidget(page)
            self.stack.addWidget(scroll)
        self.nav.button(0).setChecked(True)

        self._status_timer = QTimer(self)
        self._status_timer.timeout.connect(self.refresh_status)
        self._status_timer.start(1000)
        self.refresh_status()

    # ------------------------------------------------------------------ helpers
    def _glyph_icon(self, glyph: str):
        from PySide6.QtGui import QIcon, QPixmap
        pm = QPixmap(40, 40)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setPen(QColor(255, 255, 255, 220))
        p.setFont(icon_font(26))
        p.drawText(QRectF(0, 0, 40, 40), Qt.AlignCenter, glyph)
        p.end()
        return QIcon(pm)

    def _card(self, layout) -> QVBoxLayout:
        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 8, 16, 8)
        cl.setSpacing(0)
        layout.addWidget(card)
        return cl

    def _row(self, card: QVBoxLayout, title: str, hint: str = "", control: QWidget | None = None, below: bool = False):
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(0, 10, 0, 10)
        outer.setSpacing(8)
        line = QHBoxLayout()
        texts = QVBoxLayout()
        texts.setSpacing(2)
        t = QLabel(title)
        t.setObjectName("rowtitle")
        texts.addWidget(t)
        if hint:
            hl = QLabel(hint)
            hl.setObjectName("hint")
            hl.setWordWrap(True)
            texts.addWidget(hl)
        line.addLayout(texts, 1)
        if control is not None and not below:
            line.addWidget(control, 0, Qt.AlignRight | Qt.AlignVCenter)
        outer.addLayout(line)
        if control is not None and below:
            outer.addWidget(control)
        if card.count():
            sep = QFrame()
            sep.setObjectName("sep")
            sep.setFixedHeight(1)
            card.addWidget(sep)
        card.addWidget(w)
        return w

    def _toggle(self, name: str) -> Toggle:
        t = Toggle(bool(getattr(self.s, name)))
        t.set_accent(self.accent)
        t.toggled.connect(lambda v: self.ctl.change(name, bool(v)))
        self._toggles.append(t)
        return t

    def _slider(self, name: str, lo: int, hi: int, suffix: str = "", on_release: bool = False, fmt=None) -> QWidget:
        box = QWidget()
        bl = QHBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        sl = QSlider(Qt.Horizontal)
        sl.setRange(lo, hi)
        sl.setValue(int(getattr(self.s, name)))
        sl.setMinimumWidth(220)
        val = QLabel()
        val.setMinimumWidth(64)
        val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        show = fmt or (lambda v: f"{v}{suffix}")
        val.setText(show(sl.value()))
        sl.valueChanged.connect(lambda v: val.setText(show(v)))
        if on_release:
            sl.sliderReleased.connect(lambda: self.ctl.change(name, sl.value()))
            sl.valueChanged.connect(lambda v: None if sl.isSliderDown() else self.ctl.change(name, v))
        else:
            sl.valueChanged.connect(lambda v: self.ctl.change(name, v))
        bl.addWidget(sl, 1)
        bl.addWidget(val)
        return box

    def _segmented(self, name: str, options) -> Segmented:
        seg = Segmented(options, getattr(self.s, name))
        seg.changed.connect(lambda v: self.ctl.change(name, v))
        return seg

    # ------------------------------------------------------------------ pages
    def _page_light(self, pl):
        self.preview = LightPreview(self.ctl)
        pl.addWidget(self.preview)
        c = self._card(pl)
        self._row(c, "Show the edge light", "Light along the edges of the Glowbeat window in the album's colors, "
                  "moving with the beat.",
                  self._toggle("light_enabled"))
        self._row(c, "Style", "", self._segmented("style", [(k, STYLE_LABELS[k]) for k in STYLES]), below=True)
        self._row(c, "Where", "", self._segmented("placement", [(k, PLACEMENT_LABELS[k]) for k in PLACEMENTS]), below=True)
        c = self._card(pl)
        self._row(c, "Thickness", "", self._slider("thickness", 16, 200, " px", on_release=True), below=True)
        self._row(c, "Brightness", "", self._slider("brightness", 10, 100, "%"), below=True)
        self._row(c, "Beat reaction", "How hard the light kicks on each beat.", self._slider("beat_reaction", 0, 100, "%"), below=True)
        self._row(c, "Color movement", "How fast the colors travel around the screen.", self._slider("drift_speed", 0, 100, "%"), below=True)
        c = self._card(pl)
        pick = QPushButton("Pick a color")
        pick.clicked.connect(self._pick_color)
        box = QWidget()
        bl = QHBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(pick)
        self.album_toggle = self._toggle("use_album_colors")
        bl.addWidget(self.album_toggle)
        self._row(c, "Album art colors", "Off uses one color you pick.", box)

    def _page_lyrics(self, pl):
        c = self._card(pl)
        self._row(c, "Size", "Pick Lyrics on the Now Playing panel to see them. They light up word by word, "
                  "like Apple Music.", self._slider("lyrics_size", 18, 90, " px", on_release=True), below=True)
        c = self._card(pl)

        def fmt(v):
            v = int(round(v / 50.0) * 50)
            if v == 0:
                return "on time"
            return f"{abs(v) / 1000:.2f}s {'sooner' if v > 0 else 'later'}"
        self._row(c, "Timing for every song", "Move all lyrics sooner or later.",
                  self._slider("lyrics_offset_ms", -3000, 3000, fmt=fmt), below=True)
        box = QWidget()
        bl = QHBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        for text, d in (("Show sooner", 250), ("Show later", -250), ("Reset", None)):
            b = QPushButton(text)
            b.clicked.connect(lambda _c=False, d=d: self.ctl.nudge_song(d))
            bl.addWidget(b)
        bl.addStretch(1)
        self._row(c, "Timing for this song", "Fixes one song without touching the others.", box, below=True)

    def _page_wallpaper(self, pl):
        c = self._card(pl)
        self._row(c, "Moving wallpaper", "The Glowbeat window's background flows with the album's colors and art "
                  "while music plays. Off, it holds still.", self._toggle("wallpaper_enabled"))
        self._row(c, "Look", "", self._segmented("wallpaper_style", [("living", "Living colors"), ("cover", "Album art")]), below=True)
        self._row(c, "Motion", "", self._slider("wallpaper_motion", 0, 100, "%"), below=True)
        hint = QLabel("Tip: F11 or Esc takes the window out of full screen, F11 puts it back. Space plays or pauses, "
                      "and the arrow keys browse the albums.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        pl.addWidget(hint)

    def _page_stickers(self, pl):
        top = QHBoxLayout()
        add = QPushButton("Add a sticker from a photo")
        add.setObjectName("accent")
        add.setCursor(Qt.PointingHandCursor)
        add.clicked.connect(self._add_sticker)
        top.addWidget(add)
        top.addStretch(1)
        pl.addLayout(top)
        hint = QLabel("Glowbeat cuts the subject out of the photo and gives it a white sticker border. Drag stickers "
                      "anywhere on your desktop, scroll on one to resize it, and right click for more.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        pl.addWidget(hint)
        self.sticker_list = QVBoxLayout()
        self.sticker_list.setSpacing(8)
        pl.addLayout(self.sticker_list)
        self._fill_stickers()

    def _fill_stickers(self):
        while self.sticker_list.count():
            it = self.sticker_list.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        if not self.s.stickers:
            empty = QLabel("No stickers yet.")
            empty.setObjectName("hint")
            self.sticker_list.addWidget(empty)
            return
        for st in self.s.stickers:
            row = QFrame()
            row.setObjectName("card")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(10, 8, 10, 8)
            thumb = QLabel()
            img = QImage(st["src"])
            thumb.setPixmap(make_round_pixmap(img, 44, 10))
            rl.addWidget(thumb)
            name = QLabel(os.path.basename(st["src"]))
            rl.addWidget(name, 1)
            rm = QPushButton("Remove")
            rm.clicked.connect(lambda _c=False, sid=st["id"]: (self.ctl.remove_sticker(sid), self._fill_stickers()))
            rl.addWidget(rm)
            self.sticker_list.addWidget(row)

    def _add_sticker(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose a photo", os.path.expanduser("~/Pictures"),
                                              "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif)")
        if path:
            self.ctl.add_sticker(path)
            self._fill_stickers()

    def _page_monitors(self, pl):
        c = self._card(pl)
        self.map = monitors.MonitorMap(self.s, self.accent)
        self.map.clicked.connect(self._monitor_clicked)
        c.addWidget(self.map)
        self.map_hint = QLabel()
        self.map_hint.setObjectName("hint")
        self.map_hint.setWordWrap(True)
        c.addWidget(self.map_hint)
        ident = QPushButton("Identify monitors")
        ident.clicked.connect(self.ctl.identify_monitors)
        c.addWidget(ident, 0, Qt.AlignLeft)
        c.addSpacing(8)
        self.map_hint.setText("Click a monitor to open the Glowbeat window there. The glowing one has it now.")

    def _monitor_clicked(self, key: str):
        self.ctl.change("main_screen", key)
        self.map.update()

    def _page_general(self, pl):
        from . import services, system
        c = self._card(pl)
        svc = QComboBox()
        for s in services.SERVICES:
            svc.addItem(s.name, s.key)
        svc.setCurrentIndex(max(0, svc.findData(self.s.follow)))
        svc.currentIndexChanged.connect(lambda i: self.ctl.choose_service(svc.itemData(i)))
        hint = ("Glowbeat follows this app or its web player. Any music app follows whatever is playing."
                if system.IS_WINDOWS else
                "Apple Music and Spotify are read from their apps. The others play in a browser tab: in Safari or "
                "Chrome, turn on Allow JavaScript from Apple Events (Safari's Develop menu, Chrome's View, Developer).")
        self._row(c, "Music app", hint, svc)
        self.audio_status = QLabel("")
        self.audio_status.setObjectName("hint")
        if system.IS_WINDOWS:
            dev = QComboBox()
            dev.addItem("Automatic (recommended)", "")
            for name in self.ctl.audio_devices():
                dev.addItem(name, name)
            dev.setCurrentIndex(max(0, dev.findData(self.s.audio_device)))
            dev.currentIndexChanged.connect(lambda i: self.ctl.change("audio_device", dev.itemData(i)))
            self._row(c, "Listen to", "Automatic listens to your music app directly, so any headphones or speakers "
                      "work. Glowbeat never uses your microphone.", dev)
        else:
            self._row(c, "Listening", "Glowbeat hears your music app through Screen Recording, which macOS asks you "
                      "to allow once. It never records your screen or uses your microphone.")
        c.addWidget(self.audio_status)
        c = self._card(pl)
        self._row(c, "Pulsing menu icon" if system.IS_MAC else "Pulsing tray icon",
                  "The album cover icon glows with the beat.", self._toggle("tray_pulse"))
        self._row(c, "Optimized mode", "30 frames per second and lighter work. Turns on by itself on battery.",
                  self._toggle("optimized"))
        self._row(c, system.start_at_login_label(), "", self._toggle("start_with_windows"))
        logs = QPushButton("Open log folder")
        logs.clicked.connect(self.ctl.open_logs)
        where = "your Library folder" if system.IS_MAC else "your AppData folder"
        self._row(c, f"{APP_NAME} {APP_VERSION}", f"Settings and logs live in {where}.", logs)

    # ------------------------------------------------------------------ live updates
    def refresh_status(self):
        t = self.ctl.track
        if self.ctl.track_key:
            state = "" if self.ctl.playing else "  (paused)"
            self.now.setText(f"{t.title}\n{t.artist}{state}")
        else:
            self.now.setText(self.ctl.play_prompt())
        if hasattr(self, "audio_status"):
            self.audio_status.setText(f"Hearing: {self.ctl.audio_status()}")

    def set_accent(self, rgb):
        self.accent = QColor.fromRgbF(*rgb)
        self.setStyleSheet(stylesheet(self.accent))
        for t in self._toggles:
            t.set_accent(self.accent)
        if hasattr(self, "map"):
            self.map.accent = self.accent
            self.map.update()
        self._backdrop = None
        self.update()

    def _pick_color(self):
        c = QColorDialog.getColor(QColor(self.s.custom_color), self, "Light color")
        if c.isValid():
            self.ctl.change("custom_color", c.name())
            self.album_toggle.setChecked(False)  # also tells the app to use the picked color

    # ------------------------------------------------------------------ window chrome
    def paintEvent(self, e):
        p = QPainter(self)
        r = QRectF(MARGIN, MARGIN, self.width() - MARGIN * 2, self.height() - MARGIN * 2)
        if self._backdrop is None:
            self._backdrop = glass_backdrop(self.ctl.cover, int(r.width()), int(r.height()))
        paint_glass(p, r, T.R_PANEL, self._backdrop, self.accent, tint_alpha=0.7)
        # an inset sidebar, its corners concentric with the window's (22 - 8 = 14)
        p.setRenderHint(QPainter.Antialiasing)
        side = QRectF(r.x() + 8, r.y() + 8, 212, r.height() - 16)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 12))
        p.drawRoundedRect(side, T.R_PANEL - 8, T.R_PANEL - 8)
        p.end()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPosition() - QPointF(self.pos())

    def mouseMoveEvent(self, e):
        if self._drag is not None and e.buttons() & Qt.LeftButton:
            self.move((e.globalPosition() - self._drag).toPoint())

    def mouseReleaseEvent(self, e):
        self._drag = None

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close()

