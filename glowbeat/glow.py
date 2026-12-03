"""The math behind the edge light.

Each screen gets four thin windows (top, bottom, left, right). For every
window we precompute, on a coarse grid, how far each point is from the
nearest screen edge and where that point sits along the screen's outline.
Each frame then only needs a few cheap numpy operations.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .palette import LUT_SIZE

GRID_MIN, GRID_MAX = 3, 8
TARGET_CELLS = 60000  # computed points per screen per frame; the glow is soft so a coarse grid is invisible


def auto_grid(width: int, height: int, band: int) -> int:
    px = 2.0 * (width + height) * band
    return int(min(GRID_MAX, max(GRID_MIN, math.ceil(math.sqrt(px / TARGET_CELLS)))))


def smoothstep(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


def _stretch(a: np.ndarray, h: int, w: int) -> np.ndarray:
    """Bilinear resize with edge clamping, like a smooth QPainter upscale."""
    sh, sw = a.shape[:2]
    if (sh, sw) == (h, w):
        return a
    ys = np.clip((np.arange(h) + 0.5) * sh / h - 0.5, 0, sh - 1)
    xs = np.clip((np.arange(w) + 0.5) * sw / w - 0.5, 0, sw - 1)
    y0 = np.floor(ys).astype(int); x0 = np.floor(xs).astype(int)
    y1 = np.minimum(y0 + 1, sh - 1); x1 = np.minimum(x0 + 1, sw - 1)
    fy = (ys - y0)[:, None, None]; fx = (xs - x0)[None, :, None]
    top = a[y0][:, x0] * (1 - fx) + a[y0][:, x1] * fx
    bot = a[y1][:, x0] * (1 - fx) + a[y1][:, x1] * fx
    return top * (1 - fy) + bot * fy


@dataclass
class Strip:
    name: str
    x: int
    y: int
    w: int
    h: int
    lw: int
    lh: int
    d: np.ndarray          # distance to nearest screen edge, px
    d2: np.ndarray         # d squared (for wide glow layers)
    dl2: np.ndarray        # squared distance to the rounded outline itself (for thin bright lines)
    s: np.ndarray          # position along the outline, 0..1 clockwise from top left
    s_lut: np.ndarray      # s * LUT_SIZE
    base_weight: np.ndarray
    weight: np.ndarray = field(default=None)  # placement mask, set by apply_placement
    active: bool = True
    out: np.ndarray = field(default=None)
    # screen position of each grid point (for placement masks)
    px: np.ndarray = field(default=None)
    py: np.ndarray = field(default=None)
    edge: np.ndarray = field(default=None)  # (4, h, w) share of each edge: top, right, bottom, left
    trig: dict = field(default_factory=dict)  # precomputed sin/cos of s for moving patterns


@dataclass
class FrameParams:
    thickness: float = 70.0   # px, base reach of the light
    intensity: float = 1.0    # 0..1 overall alpha
    phase: float = 0.0        # 0..1 color rotation around the screen
    wave_phase: float = 0.0   # free running phase for waves and aurora
    energy: float = 0.0       # 0..1 smoothed loudness
    pulse: float = 0.0        # 0..1 decaying kick
    bass: float = 0.0         # 0..1 smoothed bass
    time: float = 0.0
    style: str = "halo"
    base_thickness: float = 0.0  # the user's thickness before beat changes (0 = use thickness)
    color: float = 1.0           # 0 for black and white album colors, 1 for vivid ones
    travel: float = 0.0          # px the sparks have drifted in, summed frame by frame so speed changes stay smooth


class ScreenGlow:
    """Geometry of the light for one screen of size W x H (logical px)."""

    def __init__(self, width: int, height: int, band: int, placement: str = "all", grid: int | None = None,
                 corner: float | None = None):
        self.W = int(width)
        self.H = int(height)
        self.band = int(max(8, min(band, self.W // 3, self.H // 3)))
        # corner rounding, about like a modern screen's corner; never bigger than the band
        self.corner = float(min(self.band, max(12.0, corner if corner is not None else self.band * 0.28)))
        # how softly the glow bends around corners
        self.soft = float(max(6.0, self.band * 0.18))
        self.grid = int(grid) if grid else auto_grid(self.W, self.H, self.band)
        self.perimeter = 2.0 * (self.W + self.H)
        B = self.band
        side_h = max(1, self.H - 2 * B)
        rects = [
            ("top", 0, 0, self.W, B),
            ("bottom", 0, self.H - B, self.W, B),
            ("left", 0, B, B, side_h),
            ("right", self.W - B, B, B, side_h),
        ]
        self.strips = [self._make_strip(*r) for r in rects]
        self.wave_count = max(3, round(self.perimeter / 520.0))
        # whole numbers so every pattern joins up where the outline wraps around
        self.k1 = max(2, round(self.wave_count * 0.5))
        self.k2 = max(3, round(self.wave_count * 0.85))
        if self.k2 == self.k1:
            self.k2 += 1
        for st in self.strips:
            for name, k in (("w", self.wave_count), ("a1", self.k1), ("a2", self.k2), ("m", 3.0)):
                ang = (2 * np.pi * k * st.s).astype(np.float32)
                st.trig[name] = (np.sin(ang).astype(np.float32), np.cos(ang).astype(np.float32))
        self.apply_placement(placement)

    def _make_strip(self, name, x, y, w, h) -> Strip:
        W, H, P = self.W, self.H, self.perimeter
        lw = max(1, math.ceil(w / self.grid))
        lh = max(1, math.ceil(h / self.grid))
        xs = x + (np.arange(lw, dtype=np.float64) + 0.5) * (w / lw)
        ys = y + (np.arange(lh, dtype=np.float64) + 0.5) * (h / lh)
        X, Y = np.meshgrid(xs, ys)
        dists = np.stack([Y, W - X, H - Y, X])  # top, right, bottom, left
        k = self.soft
        m = dists.min(axis=0)
        ew = np.exp(-(dists - m) / k)           # how much each edge "owns" this point
        tot = ew.sum(axis=0)
        # smooth minimum of the four distances: glow contours bend round the corners with no crease
        d = np.maximum(0.0, m - k * np.log(tot))
        sw = (ew / tot).astype(np.float32)      # softmax edge weights, for placement masks

        # position along the outline, blended across each corner so colours and waves never jump
        corner_defs = [
            # corner point, s at corner, next edge (clockwise) and its offset, previous edge and its offset
            ((0.0, 0.0), 0.0, 0, X, 3, -Y),
            ((W, 0.0), W / P, 1, Y, 0, -(W - X)),
            ((W, H), (W + H) / P, 2, W - X, 1, -(H - Y)),
            ((0.0, H), (2 * W + H) / P, 3, H - Y, 2, -X),
        ]
        cd = np.stack([np.hypot(X - cx, Y - cy) for (cx, cy), *_ in corner_defs])
        nearest = np.argmin(cd, axis=0)
        s = np.zeros_like(X)
        for ci, ((_cx, _cy), sc, nxt, off_n, prv, off_p) in enumerate(corner_defs):
            sel = nearest == ci
            if not sel.any():
                continue
            wn, wp = ew[nxt][sel], ew[prv][sel]
            s[sel] = sc + (wn * off_n[sel] + wp * off_p[sel]) / (wn + wp + 1e-12) / P
        s = s % 1.0

        # the thin bright line follows a rectangle with small rounded corners
        R = self.corner
        dl = m.copy()
        for cx, cy in ((R, R), (W - R, R), (W - R, H - R), (R, H - R)):
            inside = (((X < cx) if cx == R else (X > cx)) & ((Y < cy) if cy == R else (Y > cy)))
            if inside.any():
                r = np.hypot(X[inside] - cx, Y[inside] - cy)
                dl[inside] = np.abs(R - r)

        d = d.astype(np.float32)
        dl = dl.astype(np.float32)
        s = s.astype(np.float32)
        return Strip(
            name=name, x=x, y=y, w=w, h=h, lw=lw, lh=lh,
            d=d, d2=(d * d).astype(np.float32), dl2=(dl * dl).astype(np.float32), s=s,
            s_lut=(s * LUT_SIZE).astype(np.float32),
            base_weight=np.ones_like(d, dtype=np.float32),
            px=X.astype(np.float32), py=Y.astype(np.float32), edge=sw,
            out=np.zeros((lh, lw, 4), dtype=np.uint8),
        )

    def apply_placement(self, placement: str) -> None:
        """Masks for where the light goes, blended between edges so there are no seams."""
        W, H = float(self.W), float(self.H)
        for st in self.strips:
            X, Y, sw = st.px, st.py, st.edge
            one, zero = np.ones_like(X), np.zeros_like(X)
            if placement == "bottom":
                side = smoothstep((Y / H - 0.45) / 0.45)
                per_edge = [zero, side, one, side]
            elif placement == "top":
                side = smoothstep(((1 - Y / H) - 0.45) / 0.45)
                per_edge = [one, side, zero, side]
            elif placement == "sides":
                tb = 1.0 - smoothstep(np.minimum(X, W - X) / W / 0.22)
                per_edge = [tb, one, tb, one]
            elif placement == "corners":
                r = 0.2 * min(W, H)
                tb = np.exp(-(np.minimum(X, W - X) / r) ** 2)
                lr = np.exp(-(np.minimum(Y, H - Y) / r) ** 2)
                per_edge = [tb, lr, tb, lr]
            else:
                per_edge = [one, one, one, one]
            w = sum(sw[i] * per_edge[i] for i in range(4))
            st.weight = (w * st.base_weight).astype(np.float32)
            st.active = bool(st.weight.max() > 0.02)

    @staticmethod
    def _shifted_sin(st: Strip, name: str, shift: float) -> np.ndarray:
        """sin(2*pi*(k*s + shift)) using precomputed sin and cos of 2*pi*k*s."""
        sn, cs = st.trig[name]
        ang = 2 * math.pi * (shift % 1.0)
        return sn * np.float32(math.cos(ang)) + cs * np.float32(math.sin(ang))

    def _sparks(self, st: Strip, p: FrameParams, base: float) -> np.ndarray:
        """Small embers near the edge that drift inward, flicker and fade out."""
        cell = max(24.0, base * 0.62)
        u = st.s.astype(np.float64) * (self.perimeter / cell)
        v = (st.d.astype(np.float64) - (p.travel % (cell * 4096.0))) / cell
        iu = np.floor(u)
        iv = np.floor(v)
        seed = iu * 127.1 + np.mod(iv, 4096.0) * 311.7
        h1 = np.mod(np.sin(seed) * 43758.5453, 1.0)
        h2 = np.mod(np.sin(seed + 17.3) * 24634.6345, 1.0)
        h3 = np.mod(np.sin(seed + 41.9) * 12793.1137, 1.0)
        live = h1 < (0.12 + 0.18 * p.energy)
        fu = u - iu - (0.25 + 0.5 * h2)
        fv = v - iv - (0.25 + 0.5 * h3)
        size = 0.016 + 0.014 * h2
        dot = np.exp(-(fu * fu + fv * fv) / size)
        twinkle = 0.55 + 0.45 * np.sin((p.time % 10000.0) * (2.0 + 4.0 * h3) + 6.283 * h1)
        fade = np.exp(-st.d / (base * 0.85))
        out = (live * dot * twinkle * fade * (0.45 + 0.55 * p.energy + 0.3 * p.pulse)).astype(np.float32)
        return np.clip(out, 0.0, 1.0)

    # ------------------------------------------------------------------
    def render_strip(self, st: Strip, p: FrameParams, lut: np.ndarray) -> np.ndarray:
        """Fill st.out with premultiplied BGRA pixels and return it."""
        if not st.active or p.intensity <= 0.001:
            st.out.fill(0)
            return st.out
        thick = max(4.0, p.thickness)
        white = None
        style = p.style
        col2_mix = None
        spark = None
        if style == "rim":
            # A light strip along the very edge of the screen: a bright saturated line,
            # a short glow that falls off quickly, a faint wide bloom on the beat and
            # small sparks that drift inward from the edge and twinkle.
            base = max(6.0, p.base_thickness or p.thickness)
            core_w = 2.4 + 2.2 * p.pulse
            a_core = np.exp(-st.dl2 / (core_w * core_w))
            r_in = base * (0.16 + 0.07 * p.pulse + 0.03 * p.energy)
            a_in = 0.9 * np.exp(-st.d / r_in)
            r_out = base * (0.5 + 0.25 * p.energy + 0.35 * p.pulse)
            a_out = (0.16 + 0.22 * p.pulse) * (0.5 + 0.5 * p.color) * np.exp(-st.d2 / (r_out * r_out))
            spark = self._sparks(st, p, base)
            a = 1.0 - (1.0 - a_core) * (1.0 - a_in) * (1.0 - a_out) * (1.0 - spark)
            white = a_core * (0.22 + 0.3 * p.pulse) + spark * 0.55
        elif style == "halo":
            # Three layers like a lens glow: a crisp line at the edge, a tight inner
            # glow and a wide soft bloom that breathes with the music.
            base = max(6.0, p.base_thickness or p.thickness)
            core_w = 1.8 + 1.6 * p.pulse
            a_core = np.exp(-st.dl2 / (core_w * core_w)) * (0.8 + 0.2 * p.pulse)
            si = base * (0.2 + 0.08 * p.pulse)
            a_in = 0.72 * np.exp(-st.d2 / (si * si))
            so = base * (0.7 + 0.3 * p.energy + 0.55 * p.pulse)
            haze = (0.2 + 0.14 * p.energy) * (0.4 + 0.6 * p.color)
            a_out = haze * np.exp(-st.d2 / (so * so))
            a = 1.0 - (1.0 - a_core) * (1.0 - a_in) * (1.0 - a_out)
            white = a_core * (0.45 + 0.35 * p.pulse)
            col2_mix = 0.5 + 0.5 * self._shifted_sin(st, "a1", 0.05 * p.time + 0.3 * p.wave_phase)
        elif style == "neon":
            halo = 0.42 * np.exp(-2.6 * st.d2 / (thick * thick))
            core_w = 2.2 + 2.5 * p.pulse
            core = np.exp(-st.dl2 / (core_w * core_w))
            a = np.maximum(halo, core)
            white = core * (0.35 + 0.4 * p.pulse)
        elif style == "pulse":
            t2 = st.d2 / (thick * thick)
            a = np.exp(-1.9 * t2)
            white = np.exp(-st.dl2 / 36.0) * 0.3 * p.pulse
        elif style == "waves":
            wave = 0.5 + 0.5 * self._shifted_sin(st, "w", -p.wave_phase)
            reach = thick * (0.55 + 0.6 * wave)
            a = np.exp(-2.3 * st.d2 / (reach * reach)) * (0.55 + 0.45 * wave)
        elif style == "aurora":
            m = (0.5 + 0.28 * self._shifted_sin(st, "a1", 0.07 * p.time + 0.6 * p.wave_phase)
                 + 0.22 * self._shifted_sin(st, "a2", -0.05 * p.time))
            reach = thick * (0.4 + 0.7 * m)
            a = np.exp(-2.2 * st.d2 / (reach * reach)) * (0.3 + 0.55 * m) * (0.55 + 0.45 * p.color)
        else:  # glow
            a = np.exp(-2.3 * st.d2 / (thick * thick))
            white = np.exp(-st.dl2 / 25.0) * 0.22 * p.pulse
        a = a * st.weight * min(1.0, p.intensity)
        np.clip(a, 0.0, 1.0, out=a)

        idx = (st.s_lut + (p.phase % 1.0) * LUT_SIZE).astype(np.int32) & (LUT_SIZE - 1)
        col = lut[idx]
        if col2_mix is not None:
            # a second copy of the colors drifting the other way gives a shimmering mix
            idx2 = (st.s_lut + ((0.5 - p.phase * 1.3) % 1.0) * LUT_SIZE).astype(np.int32) & (LUT_SIZE - 1)
            m = col2_mix[..., None]
            col = col * (1.0 - m) + lut[idx2] * m
        if style == "aurora":
            idx2 = (st.s_lut + ((0.37 - p.phase * 1.7) % 1.0) * LUT_SIZE).astype(np.int32) & (LUT_SIZE - 1)
            mix = (0.5 + 0.5 * self._shifted_sin(st, "m", 0.1 * p.time))[..., None]
            col = col * (1 - mix) + lut[idx2] * mix
        if white is not None:
            wv = np.clip(white, 0, 1)[..., None]
            col = col + (1.0 - col) * wv
        out = st.out
        a255 = a * 255.0
        out[..., 0] = (col[..., 2] * a255).astype(np.uint8)
        out[..., 1] = (col[..., 1] * a255).astype(np.uint8)
        out[..., 2] = (col[..., 0] * a255).astype(np.uint8)
        out[..., 3] = a255.astype(np.uint8)
        return out

    def compose_preview(self, p: FrameParams, lut: np.ndarray, background=(18, 18, 22), full: bool = False) -> np.ndarray:
        """Full screen RGB image, for tests and previews.

        Each strip is stretched over its own rectangle the same way the edge windows do it,
        so strips never overlap. full=True gives real pixels, otherwise grid resolution."""
        g = 1 if full else self.grid
        img = np.zeros((math.ceil(self.H / g), math.ceil(self.W / g), 3), dtype=np.float32)
        img[...] = np.array(background, dtype=np.float32)
        for st in self.strips:
            out = self.render_strip(st, p, lut).astype(np.float32)
            x0, y0 = round(st.x / g), round(st.y / g)
            x1, y1 = round((st.x + st.w) / g), round((st.y + st.h) / g)
            h, w = min(y1, img.shape[0]) - y0, min(x1, img.shape[1]) - x0
            if h <= 0 or w <= 0:
                continue
            o = _stretch(out, h, w)
            a = o[..., 3:4] / 255.0
            rgb = o[..., [2, 1, 0]]
            region = img[y0:y0 + h, x0:x0 + w]
            img[y0:y0 + h, x0:x0 + w] = rgb + region * (1 - a)
        return np.clip(img, 0, 255).astype(np.uint8)
