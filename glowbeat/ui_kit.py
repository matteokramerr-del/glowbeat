"""Shared look: the Glowbeat design system, built on Apple's Human Interface Guidelines.

  * Hierarchy comes from layout, grouping and type weight, not borders or glows.
  * One glass surface per window for controls; artwork and lists sit on it, never glass on glass.
  * Labels are monochrome in three levels; color is kept for things that are happening.
  * Corners are concentric: an inner radius is the outer radius minus the padding between them.
  * Inter (an open typeface close to San Francisco) for all interface text, Inter Display from 20 px.
"""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QAbstractButton, QButtonGroup, QHBoxLayout, QPushButton, QSizePolicy, QWidget

FONT_FAMILIES = ["Inter", "Segoe UI Variable Text", "Segoe UI", "DejaVu Sans"]
DISPLAY_FAMILIES = ["Inter Display", "Inter", "Segoe UI Variable Display", "Segoe UI", "DejaVu Sans"]
ICON_FAMILIES = ["Segoe Fluent Icons", "Segoe MDL2 Assets"]
_INTER_FILES = ("Inter-Regular.ttf", "Inter-Medium.ttf", "Inter-SemiBold.ttf", "Inter-Bold.ttf",
                "InterDisplay-Medium.ttf", "InterDisplay-SemiBold.ttf", "InterDisplay-Bold.ttf")
_inter_loaded = False


def _load_inter() -> None:
    global _inter_loaded
    if _inter_loaded:
        return
    _inter_loaded = True
    import os
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication
    if QApplication.instance() is None:
        _inter_loaded = False
        return
    folder = os.path.join(os.path.dirname(__file__), "fonts")
    for name in _INTER_FILES:
        path = os.path.join(folder, name)
        if os.path.exists(path):
            QFontDatabase.addApplicationFont(path)


class T:
    """Design tokens. Label and fill colors are Apple's dark appearance values."""
    LABEL = QColor(255, 255, 255, 242)
    SECONDARY = QColor(235, 235, 245, 153)     # secondaryLabel, 60 %
    TERTIARY = QColor(235, 235, 245, 77)       # tertiaryLabel, 30 %
    QUATERNARY = QColor(235, 235, 245, 41)     # quaternaryLabel, 16 %
    FILL = QColor(120, 120, 128, 92)           # systemFill, 36 %
    FILL2 = QColor(120, 120, 128, 82)          # secondarySystemFill
    FILL3 = QColor(118, 118, 128, 61)          # tertiarySystemFill
    FILL4 = QColor(118, 118, 128, 46)          # quaternarySystemFill
    SEPARATOR = QColor(84, 84, 88, 153)
    BRAND = QColor(124, 92, 255)               # Glowbeat's own accent for its controls, used sparingly
    # spacing on a 4 point grid, radii concentric with their padding
    PAD = 12
    R_PANEL = 22
    R_INNER = 10        # R_PANEL - PAD
    R_THUMB = 6
    R_CONTROL = 8


def font(px: float, weight=400, display: bool | None = None) -> QFont:
    """Interface text. Large sizes switch to the display cut and tighten slightly, like San Francisco."""
    _load_inter()
    f = QFont()
    big = px >= 20 if display is None else display
    f.setFamilies(DISPLAY_FAMILIES if big else FONT_FAMILIES)
    f.setPixelSize(max(6, int(round(px))))
    if isinstance(weight, int):
        weight = QFont.Weight(min(900, max(100, int(round(weight / 100.0)) * 100)))
    f.setWeight(weight)
    if big:
        f.setLetterSpacing(QFont.PercentageSpacing, 98.5)
    f.setHintingPreference(QFont.PreferNoHinting)
    return f


# lyric fonts bundled with the app (all SIL Open Font License, see fonts/OFL-*.txt)
LYRIC_FONT_FILES = {
    "clean": "Poppins-ExtraBold.ttf",
    "heavy": "ArchivoBlack-Regular.ttf",
    "poster": "Anton-Regular.ttf",
    "elegant": "DMSerifDisplay-Regular.ttf",
    "slab": "AlfaSlabOne-Regular.ttf",
}
_lyric_families: dict = {}


def display_family(key: str = "clean") -> str:
    """Family name of a bundled lyric font, loaded once. Empty if it could not load."""
    if key not in _lyric_families:
        import os
        from PySide6.QtGui import QFontDatabase
        path = os.path.join(os.path.dirname(__file__), "fonts", LYRIC_FONT_FILES.get(key, LYRIC_FONT_FILES["clean"]))
        fid = QFontDatabase.addApplicationFont(path) if os.path.exists(path) else -1
        fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
        _lyric_families[key] = fams[0] if fams else ""
    return _lyric_families[key]


def display_font(px: float, key: str = "clean") -> QFont:
    f = QFont()
    fam = display_family(key)
    f.setFamilies(([fam] if fam else []) + ["Segoe UI Black", "Segoe UI", "Arial Black"])
    f.setPixelSize(max(6, int(round(px))))
    if key == "clean":
        f.setWeight(QFont.ExtraBold)
    elif not fam:
        f.setWeight(QFont.Black)
    f.setHintingPreference(QFont.PreferNoHinting)
    return f


def icon_font(px: float) -> QFont:
    f = QFont()
    f.setFamilies(ICON_FAMILIES)
    f.setPixelSize(max(6, int(px)))
    return f


def rgbf(c) -> QColor:
    return QColor.fromRgbF(float(c[0]), float(c[1]), float(c[2]))


def with_alpha(c: QColor, a: float) -> QColor:
    q = QColor(c)
    q.setAlphaF(max(0.0, min(1.0, a)))
    return q


def blur_image(img: QImage, radius: float) -> QImage:
    """Fast, smooth blur: halve the image until one pixel covers the radius, then grow it back."""
    if img is None or img.isNull():
        return img
    w, h = img.width(), img.height()
    cur = img.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    scale = 1.0
    while scale * 2 <= max(1.0, radius) and cur.width() > 2 and cur.height() > 2:
        cur = cur.scaled(max(1, cur.width() // 2), max(1, cur.height() // 2), Qt.IgnoreAspectRatio,
                         Qt.SmoothTransformation)
        scale *= 2
    while cur.width() < w or cur.height() < h:
        nw, nh = min(w, cur.width() * 2), min(h, cur.height() * 2)
        cur = cur.scaled(nw, nh, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    if cur.size() != img.size():
        cur = cur.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return cur


def cover_crop(img: QImage, w: int, h: int) -> QImage:
    """Scale to fill w x h, cropping the overflow (like CSS object-fit: cover)."""
    if img is None or img.isNull() or w <= 0 or h <= 0:
        return QImage()
    scaled = img.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    x = (scaled.width() - w) // 2
    y = (scaled.height() - h) // 2
    return scaled.copy(x, y, w, h)


def rounded_path(r: QRectF, radius: float) -> QPainterPath:
    p = QPainterPath()
    p.addRoundedRect(r, radius, radius)
    return p


_shadow_cache: dict = {}


def shadow_image(w: int, h: int, radius: float, blur: float, alpha: float = 0.55) -> QImage:
    key = (w, h, int(radius), int(blur), round(alpha, 2))
    img = _shadow_cache.get(key)
    if img is not None:
        return img
    pad = int(blur * 2)
    img = QImage(w + pad * 2, h + pad * 2, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.fillPath(rounded_path(QRectF(pad, pad, w, h), radius), QColor(0, 0, 0, int(255 * alpha)))
    p.end()
    img = blur_image(img, blur)
    if len(_shadow_cache) > 32:
        _shadow_cache.clear()
    _shadow_cache[key] = img
    return img


def paint_glass(p: QPainter, r: QRectF, radius: float, backdrop: QImage | None, accent: QColor,
                shadow: bool = True, tint_alpha: float = 0.6) -> None:
    """The one glass surface a window gets, after Liquid Glass's regular variant.

    Color from the artwork passes through (the blurred backdrop), the luminosity is pulled
    down so labels stay legible, a soft shadow lifts it off the desktop, and a light rim
    along the top edge reads as a specular highlight instead of a border.
    """
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    if shadow:
        blur = 22.0
        sh = shadow_image(int(r.width()), int(r.height()), radius, blur, alpha=0.42)
        pad = int(blur * 2)
        p.drawImage(QPointF(r.x() - pad, r.y() - pad + 10), sh)
    path = rounded_path(r, radius)
    p.save()
    p.setClipPath(path, Qt.IntersectClip)
    if backdrop is not None and not backdrop.isNull():
        p.drawImage(r, backdrop)
    else:
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, with_alpha(accent.darker(300), 1.0))
        g.setColorAt(1, QColor(18, 18, 22))
        p.fillRect(r, g)
    p.fillRect(r, QColor(20, 20, 24, int(255 * tint_alpha)))
    sheen = QLinearGradient(r.topLeft(), QPointF(r.x(), r.y() + min(60.0, r.height() * 0.5)))
    sheen.setColorAt(0, QColor(255, 255, 255, 20))
    sheen.setColorAt(1, QColor(255, 255, 255, 0))
    p.fillRect(r, sheen)
    p.restore()
    rim = QLinearGradient(r.topLeft(), r.bottomLeft())
    rim.setColorAt(0.0, QColor(255, 255, 255, 92))
    rim.setColorAt(0.35, QColor(255, 255, 255, 22))
    rim.setColorAt(1.0, QColor(255, 255, 255, 12))
    p.setPen(QPen(rim, 1.0))
    p.setBrush(Qt.NoBrush)
    p.drawPath(rounded_path(r.adjusted(0.5, 0.5, -0.5, -0.5), radius - 0.5))
    p.restore()


def glass_backdrop(cover: QImage | None, w: int, h: int) -> QImage | None:
    """Blurred artwork sized for a glass panel: its color shows through, its detail doesn't."""
    if cover is None or cover.isNull() or w <= 0 or h <= 0:
        return None
    small = cover_crop(cover, max(8, w // 18), max(8, h // 18))
    small = blur_image(small, 3)
    return small.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


def scene_backdrop(scene: QImage | None, src: QRectF, w: int, h: int) -> QImage | None:
    """The part of the moving wallpaper behind a panel, softened like frosted glass.

    src is where the panel sits, in the scene image's own pixels.
    """
    if scene is None or scene.isNull() or w <= 0 or h <= 0:
        return None
    r = src.intersected(QRectF(scene.rect()))
    if r.width() < 1 or r.height() < 1:
        return None
    crop = scene.copy(r.toAlignedRect())
    small = crop.scaled(max(8, w // 16), max(6, h // 16), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    small = blur_image(small, 2)
    return small.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


def paint_art(p: QPainter, r: QRectF, img: QImage | None, radius: float, shadow: bool = True,
              placeholder: QColor | None = None, dim: float = 0.0) -> None:
    """Album artwork: rounded, with a soft shadow and a faint inner edge so dark covers keep their shape."""
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    if shadow:
        blur = max(6.0, r.width() * 0.08)
        sh = shadow_image(int(r.width()), int(r.height()), radius, blur, alpha=0.45)
        pad = int(blur * 2)
        p.drawImage(QRectF(r.x() - pad, r.y() - pad + blur * 0.4, r.width() + pad * 2, r.height() + pad * 2), sh)
    path = rounded_path(r, radius)
    p.save()
    p.setClipPath(path, Qt.IntersectClip)   # keep any clip the caller set
    if img is not None and not img.isNull():
        p.drawImage(r, img)
    else:
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        base = placeholder or QColor(70, 70, 78)
        g.setColorAt(0, base)
        g.setColorAt(1, base.darker(220))
        p.fillRect(r, g)
    if dim > 0:
        p.fillRect(r, QColor(0, 0, 0, int(255 * min(1.0, dim))))
    p.restore()
    p.setPen(QPen(QColor(255, 255, 255, 22), 1.0))
    p.setBrush(Qt.NoBrush)
    p.drawPath(rounded_path(r.adjusted(0.5, 0.5, -0.5, -0.5), max(0.0, radius - 0.5)))
    p.restore()


# ---------------------------------------------------------------------- controls
class Toggle(QAbstractButton):
    """An iOS style switch."""

    def __init__(self, checked: bool = False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(40, 24)
        self._pos = 1.0 if checked else 0.0
        self.accent = QColor(T.BRAND)
        self._anim = QVariantAnimation(self, duration=160, easingCurve=QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)
        self.toggled.connect(self._animate)

    def _on_anim(self, v):
        self._pos = float(v)
        self.update()

    def _animate(self, on: bool):
        self._anim.stop()
        self._anim.setStartValue(self._pos)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def sizeHint(self):
        return QSize(40, 24)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(1, 1, self.width() - 2, self.height() - 2)
        off = QColor(T.FILL)
        on = self.accent
        c = QColor(
            int(off.red() + (on.red() - off.red()) * self._pos),
            int(off.green() + (on.green() - off.green()) * self._pos),
            int(off.blue() + (on.blue() - off.blue()) * self._pos),
            int(off.alpha() + (255 - off.alpha()) * self._pos),
        )
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        d = r.height() - 4
        x = r.x() + 2 + (r.width() - d - 4) * self._pos
        p.setBrush(QColor(0, 0, 0, 50))
        p.drawEllipse(QRectF(x, r.y() + 2.6, d, d))
        p.setBrush(QColor(255, 255, 255))
        p.drawEllipse(QRectF(x, r.y() + 2, d, d))
        p.end()

    def set_accent(self, c: QColor):
        self.accent = QColor(c)
        self.update()


class Segmented(QWidget):
    """A row of options where exactly one is selected."""
    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str]], value: str, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[str, QPushButton] = {}
        for key, label in options:
            b = QPushButton(label)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setObjectName("seg")
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            self.group.addButton(b)
            self.buttons[key] = b
            lay.addWidget(b)
            b.clicked.connect(lambda _c=False, k=key: self.changed.emit(k))
        self.set_value(value)
        self.setObjectName("segbox")
        self.setAttribute(Qt.WA_StyledBackground, True)   # so the track behind the options paints

    def set_value(self, value: str):
        b = self.buttons.get(value)
        if b:
            b.setChecked(True)


def stylesheet(accent: QColor) -> str:
    """Widget styles: Apple-like grouped rows, neutral segmented controls, thin sliders."""
    _load_inter()
    a = T.BRAND.name()
    return f"""
    QWidget {{ color: rgba(255,255,255,242); font-family: "Inter", "Segoe UI Variable Text", "Segoe UI"; font-size: 13px; }}
    QLabel#title {{ font-family: "Inter Display", "Inter"; font-size: 22px; font-weight: 700; }}
    QLabel#section {{ font-size: 13px; font-weight: 600; color: rgba(235,235,245,153); padding: 0 4px; }}
    QLabel#hint {{ color: rgba(235,235,245,153); font-size: 12px; }}
    QLabel#rowtitle {{ font-size: 13px; }}
    QFrame#card {{ background: rgba(255,255,255,13); border: none; border-radius: 12px; }}
    QFrame#sep {{ background: rgba(84,84,88,140); border: none; }}
    QPushButton {{ background: rgba(118,118,128,61); border: none; border-radius: 8px; padding: 6px 14px; font-weight: 500; }}
    QPushButton:hover {{ background: rgba(118,118,128,92); }}
    QPushButton:pressed {{ background: rgba(118,118,128,46); }}
    QPushButton#accent {{ background: {a}; color: white; font-weight: 600; }}
    QPushButton#nav {{ background: transparent; border: none; border-radius: 8px; padding: 6px 8px; text-align: left;
                      font-size: 13px; color: rgba(255,255,255,235); }}
    QPushButton#nav:hover {{ background: rgba(118,118,128,46); }}
    QPushButton#nav:checked {{ background: {a}; color: white; font-weight: 500; }}
    QWidget#segbox {{ background: rgba(118,118,128,61); border-radius: 8px; }}
    QPushButton#seg {{ background: transparent; border: none; border-radius: 6px; padding: 4px 8px; font-size: 12px;
                      font-weight: 500; color: rgba(255,255,255,220); }}
    QPushButton#seg:hover {{ background: rgba(255,255,255,14); }}
    QPushButton#seg:checked {{ background: rgba(255,255,255,46); color: white; font-weight: 600; }}
    QPushButton#close {{ background: transparent; border: none; font-size: 13px; padding: 4px 9px; border-radius: 13px;
                        color: rgba(235,235,245,153); }}
    QPushButton#close:hover {{ background: rgba(118,118,128,92); color: white; }}
    QSlider::groove:horizontal {{ height: 4px; background: rgba(118,118,128,92); border-radius: 2px; }}
    QSlider::sub-page:horizontal {{ background: {a}; border-radius: 2px; }}
    QSlider::handle:horizontal {{ background: white; width: 18px; height: 18px; margin: -7px 0; border-radius: 9px;
                                 border: 0.5px solid rgba(0,0,0,40); }}
    QComboBox {{ background: rgba(118,118,128,61); border: none; border-radius: 8px; padding: 5px 10px; min-width: 170px; }}
    QComboBox:hover {{ background: rgba(118,118,128,92); }}
    QComboBox::drop-down {{ border: none; width: 22px; }}
    QComboBox QAbstractItemView {{ background: #2a2a2e; border: 1px solid rgba(255,255,255,30); border-radius: 8px;
                                  selection-background-color: {a}; outline: none; padding: 4px; }}
    QScrollArea {{ background: transparent; border: none; }}
    QScrollArea > QWidget > QWidget {{ background: transparent; }}
    QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: rgba(235,235,245,60); border-radius: 3px; min-height: 30px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
    QMenu {{ background: #2a2a2e; border: 1px solid rgba(255,255,255,26); border-radius: 10px; padding: 5px; }}
    QMenu::item {{ padding: 5px 22px 5px 12px; border-radius: 6px; }}
    QMenu::item:selected {{ background: {a}; color: white; }}
    QMenu::item:disabled {{ color: rgba(235,235,245,77); }}
    QMenu::separator {{ height: 1px; background: rgba(84,84,88,153); margin: 4px 10px; }}
    QMenu::indicator {{ width: 14px; height: 14px; }}
    QToolTip {{ background: #2a2a2e; color: white; border: 1px solid rgba(255,255,255,26); border-radius: 6px; padding: 4px 8px; }}
    """


def make_round_pixmap(img: QImage, size: int, radius: float) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    if img is None or img.isNull():
        return pm
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.setClipPath(rounded_path(QRectF(0, 0, size, size), radius))
    p.drawImage(QRectF(0, 0, size, size), cover_crop(img, size, size))
    p.end()
    return pm
