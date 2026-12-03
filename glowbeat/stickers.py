"""Photo stickers for the desktop: cut out the subject, add a white die-cut border and a soft shadow."""
from __future__ import annotations

import hashlib
import os
import uuid

import numpy as np
from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QMenu, QWidget

from . import log
from .paths import data_dir
from .ui_kit import blur_image

_log = log.get("stickers")

MAX_SIDE = 640


def qimage_to_rgba(img: QImage) -> np.ndarray:
    img = img.convertToFormat(QImage.Format_RGBA8888)
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    buf = np.frombuffer(img.constBits(), dtype=np.uint8, count=bpl * h).reshape(h, bpl)
    return buf[:, : w * 4].reshape(h, w, 4).copy()


def rgba_to_qimage(arr: np.ndarray) -> QImage:
    arr = np.ascontiguousarray(arr)
    h, w = arr.shape[:2]
    return QImage(arr.data, w, h, w * 4, QImage.Format_RGBA8888).copy()


def _dilate(mask: np.ndarray, r: int) -> np.ndarray:
    out = mask.copy()
    for _ in range(max(0, r)):
        m = out.copy()
        m[1:, :] |= out[:-1, :]
        m[:-1, :] |= out[1:, :]
        m[:, 1:] |= out[:, :-1]
        m[:, :-1] |= out[:, 1:]
        out = m
    return out


def cutout_mask(rgb: np.ndarray) -> np.ndarray | None:
    """Foreground mask (bool) by removing the background that touches the photo's border.

    Works well for subjects on plain or simple backgrounds. Returns None when it
    can't find a clear subject, so the whole photo is used instead.
    """
    h, w = rgb.shape[:2]
    scale = max(1, int(max(h, w) / 220))
    small = rgb[::scale, ::scale].astype(np.float32)
    sh, sw = small.shape[:2]
    border = np.concatenate([small[0], small[-1], small[:, 0], small[:, -1]])
    bg = np.median(border, axis=0)
    spread = float(np.median(np.linalg.norm(border - bg, axis=1)))
    tol = max(28.0, min(70.0, spread * 2.5 + 22.0))
    near = np.linalg.norm(small - bg, axis=2) < tol
    seed = np.zeros_like(near)
    seed[0, :] = near[0, :]
    seed[-1, :] = near[-1, :]
    seed[:, 0] = near[:, 0]
    seed[:, -1] = near[:, -1]
    region = seed
    for _ in range(sh + sw):
        grown = _dilate(region, 1) & near
        if (grown == region).all():
            break
        region = grown
    fg = ~region
    share = fg.mean()
    if share < 0.04 or share > 0.96:
        return None
    # fill small holes inside the subject: background pockets not touching the border stay foreground already
    big = np.repeat(np.repeat(fg, scale, axis=0), scale, axis=1)[:h, :w]
    if big.shape != (h, w):
        pad = np.zeros((h, w), bool)
        pad[: big.shape[0], : big.shape[1]] = big
        big = pad
    return big


def make_sticker(src: str, cutout: bool = True) -> QImage:
    img = QImage(src)
    if img.isNull():
        raise ValueError(f"cannot open {src}")
    if max(img.width(), img.height()) > MAX_SIDE:
        img = img.scaled(MAX_SIDE, MAX_SIDE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    rgba = qimage_to_rgba(img)
    alpha = rgba[..., 3] > 16
    has_alpha = (~alpha).mean() > 0.02
    if not has_alpha and cutout:
        m = cutout_mask(rgba[..., :3])
        if m is not None:
            alpha = m
            has_alpha = True
    h, w = alpha.shape
    if not has_alpha:
        # no cutout: rounded rectangle photo
        yy, xx = np.mgrid[0:h, 0:w]
        rr = int(min(h, w) * 0.08)
        cx = np.clip(xx, rr, w - rr - 1)
        cy = np.clip(yy, rr, h - rr - 1)
        alpha = (xx - cx) ** 2 + (yy - cy) ** 2 <= rr * rr
    border = max(6, int(max(h, w) * 0.025))
    pad = border * 4
    H, W = h + pad * 2, w + pad * 2
    full = np.zeros((H, W), bool)
    full[pad:pad + h, pad:pad + w] = alpha
    outline = _dilate(full, border)
    # soft edges: blur the masks a little through Qt
    def soft(mask: np.ndarray, radius: float) -> QImage:
        a = np.zeros((H, W, 4), np.uint8)
        a[..., 3] = mask.astype(np.uint8) * 255
        return blur_image(rgba_to_qimage(a), radius)

    shadow = soft(outline, border * 1.6)
    out = QImage(W, H, QImage.Format_ARGB32_Premultiplied)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    # shadow
    sh = QImage(shadow)
    sp = QPainter(sh)
    sp.setCompositionMode(QPainter.CompositionMode_SourceIn)
    sp.fillRect(sh.rect(), QColor(0, 0, 0, 120))
    sp.end()
    p.drawImage(QPointF(0, border * 0.6), sh)
    # white die-cut border
    ol = soft(outline, 1.2)
    op = QPainter(ol)
    op.setCompositionMode(QPainter.CompositionMode_SourceIn)
    op.fillRect(ol.rect(), QColor(255, 255, 255))
    op.end()
    p.drawImage(0, 0, ol)
    # the photo itself, masked
    photo = np.zeros((H, W, 4), np.uint8)
    photo[pad:pad + h, pad:pad + w, :3] = rgba[..., :3]
    photo[..., 3] = full.astype(np.uint8) * 255
    pq = rgba_to_qimage(photo)
    p.drawImage(0, 0, pq)
    p.end()
    return out


def cache_path(src: str, cutout: bool) -> str:
    try:
        st = os.stat(src)
        sig = f"{src}|{st.st_size}|{int(st.st_mtime)}|{cutout}"
    except OSError:
        sig = f"{src}|{cutout}"
    d = data_dir() / "stickers"
    d.mkdir(exist_ok=True)
    return str(d / (hashlib.sha1(sig.encode("utf-8")).hexdigest()[:16] + ".png"))


def load_sticker(src: str, cutout: bool) -> QImage:
    cp = cache_path(src, cutout)
    if os.path.exists(cp):
        img = QImage(cp)
        if not img.isNull():
            return img
    img = make_sticker(src, cutout)
    img.save(cp, "PNG")
    return img


def new_sticker(src: str, screen_key: str, x: int, y: int) -> dict:
    return {"id": uuid.uuid4().hex[:10], "src": src, "screen": screen_key, "x": x, "y": y, "scale": 0.5, "cutout": True}


class StickerWindow(QWidget):
    changed = Signal(str)     # sticker id
    removed = Signal(str)

    def __init__(self, data: dict, image: QImage):
        super().__init__(None)
        self.data = data
        self.image = image
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnBottomHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowTitle("Glowbeat sticker")
        self.setCursor(Qt.OpenHandCursor)
        self._drag = None
        self._resize()

    def _resize(self):
        s = float(self.data.get("scale", 0.5))
        self.setFixedSize(max(40, int(self.image.width() * s)), max(40, int(self.image.height() * s)))
        self.update()

    def set_image(self, image: QImage):
        self.image = image
        self._resize()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(self.rect(), self.image)
        p.end()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPosition() - QPointF(self.pos())
            self.setCursor(Qt.ClosedHandCursor)
        elif e.button() == Qt.RightButton:
            m = QMenu(self)
            c = m.addAction("Cut out background")
            c.setCheckable(True)
            c.setChecked(bool(self.data.get("cutout", True)))
            c.triggered.connect(self._toggle_cutout)
            m.addAction("Bigger").triggered.connect(lambda: self._scale_by(1.15))
            m.addAction("Smaller").triggered.connect(lambda: self._scale_by(1 / 1.15))
            m.addSeparator()
            m.addAction("Remove sticker").triggered.connect(lambda: self.removed.emit(self.data["id"]))
            m.exec(e.globalPosition().toPoint())

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            self.move((e.globalPosition() - self._drag).toPoint())

    def mouseReleaseEvent(self, e):
        if self._drag is not None:
            self._drag = None
            self.setCursor(Qt.OpenHandCursor)
            self.changed.emit(self.data["id"])

    def wheelEvent(self, e):
        self._scale_by(1.08 if e.angleDelta().y() > 0 else 1 / 1.08)

    def _scale_by(self, k: float):
        c = self.geometry().center()
        self.data["scale"] = float(min(3.0, max(0.15, float(self.data.get("scale", 0.5)) * k)))
        self._resize()
        self.move(c.x() - self.width() // 2, c.y() - self.height() // 2)
        self.changed.emit(self.data["id"])

    def _toggle_cutout(self, on: bool):
        self.data["cutout"] = bool(on)
        try:
            self.set_image(load_sticker(self.data["src"], self.data["cutout"]))
        except Exception as e:
            _log.warning("sticker update failed: %s", e)
        self.changed.emit(self.data["id"])
