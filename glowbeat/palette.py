"""Pick glow colors from album art and turn them into a smooth color loop."""
from __future__ import annotations

import numpy as np

LUT_SIZE = 1024

DEFAULT_PALETTE = [(0.49, 0.36, 1.0), (0.18, 0.75, 1.0), (1.0, 0.36, 0.72)]


def rgb_to_hsv(rgb: np.ndarray) -> np.ndarray:
    """rgb (...,3) floats 0..1 -> hsv (...,3), hue 0..1."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    mx = np.max(rgb, axis=-1)
    mn = np.min(rgb, axis=-1)
    d = mx - mn
    h = np.zeros_like(mx)
    nz = d > 1e-6
    rc = np.where(nz, (mx - r) / np.where(nz, d, 1), 0)
    gc = np.where(nz, (mx - g) / np.where(nz, d, 1), 0)
    bc = np.where(nz, (mx - b) / np.where(nz, d, 1), 0)
    h = np.where(r == mx, bc - gc, np.where(g == mx, 2.0 + rc - bc, 4.0 + gc - rc))
    h = np.where(nz, (h / 6.0) % 1.0, 0.0)
    s = np.where(mx > 1e-6, d / np.where(mx > 1e-6, mx, 1), 0.0)
    return np.stack([h, s, mx], axis=-1)


def hsv_to_rgb(hsv: np.ndarray) -> np.ndarray:
    h, s, v = hsv[..., 0] % 1.0, hsv[..., 1], hsv[..., 2]
    i = np.floor(h * 6.0)
    f = h * 6.0 - i
    p = v * (1.0 - s)
    q = v * (1.0 - s * f)
    t = v * (1.0 - s * (1.0 - f))
    i = i.astype(int) % 6
    r = np.choose(i, [v, q, p, p, t, v])
    g = np.choose(i, [t, v, v, q, p, p])
    b = np.choose(i, [p, p, t, v, v, q])
    return np.stack([r, g, b], axis=-1)


def _hue_dist(a: float, b: float) -> float:
    d = abs(a - b) % 1.0
    return min(d, 1.0 - d)


def extract_palette(rgb_u8: np.ndarray, max_colors: int = 5) -> list[tuple[float, float, float]]:
    """Return 1..max_colors glow friendly colors (floats 0..1), most important first.

    rgb_u8 is an (H, W, 3) uint8 array, ideally downscaled to about 64x64.
    """
    if rgb_u8 is None or rgb_u8.size == 0:
        return list(DEFAULT_PALETTE)
    px = rgb_u8.reshape(-1, 3).astype(np.float32) / 255.0
    hsv = rgb_to_hsv(px)
    sat, val = hsv[:, 1], hsv[:, 2]

    # Vivid, reasonably bright pixels say the most about an album's mood.
    vivid = sat * np.clip(val * 1.4, 0, 1)
    weight = 0.04 + vivid ** 1.5 + 0.05 * val

    q = np.clip((px * 16).astype(int), 0, 15)
    idx = q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2]
    counts = np.bincount(idx, weights=weight, minlength=4096)
    sums = np.stack([np.bincount(idx, weights=px[:, c] * weight, minlength=4096) for c in range(3)], axis=1)
    used = counts > 0
    means = np.zeros_like(sums)
    means[used] = sums[used] / counts[used, None]

    mean_sat = float(np.average(sat, weights=0.2 + val))
    order = np.argsort(-counts)
    chosen: list[np.ndarray] = []
    chosen_w: list[float] = []
    total = counts.sum()
    for b in order:
        if counts[b] <= 0 or len(chosen) >= max_colors:
            break
        c = means[b]
        if counts[b] < total * 0.012 and chosen:
            break
        ch = rgb_to_hsv(c[None, :])[0]
        if ch[2] < 0.12:  # near black adds nothing to a glow
            continue
        too_close = False
        for prev in chosen:
            ph = rgb_to_hsv(prev[None, :])[0]
            if ch[1] > 0.2 and ph[1] > 0.2:
                if _hue_dist(ch[0], ph[0]) < 0.06 and abs(ch[2] - ph[2]) < 0.35:
                    too_close = True
                    break
            elif np.linalg.norm(c - prev) < 0.22:
                too_close = True
                break
        if too_close:
            continue
        chosen.append(c)
        chosen_w.append(float(counts[b]))

    if not chosen:
        return list(DEFAULT_PALETTE)

    # Drop washed out colors if the cover also has vivid ones.
    hs = [rgb_to_hsv(c[None, :])[0] for c in chosen]
    if any(h[1] > 0.35 for h in hs) and len(chosen) > 1:
        keep = [i for i, h in enumerate(hs) if h[1] > 0.18]
        chosen = [chosen[i] for i in keep]
        hs = [hs[i] for i in keep]

    out = []
    for h in hs:
        hh, ss, vv = float(h[0]), float(h[1]), float(h[2])
        if mean_sat < 0.12 and ss < 0.2:
            # Black and white cover: soft silver light with a cool tint.
            ss = 0.08
            vv = max(0.8, vv)
            hh = 0.6
        else:
            ss = min(1.0, ss * 1.25 + 0.05)
            vv = min(1.0, max(0.82, vv * 1.2))
        out.append(tuple(float(x) for x in hsv_to_rgb(np.array([hh, ss, vv]))))
    return out


def accent_color(palette: list[tuple[float, float, float]]) -> tuple[float, float, float]:
    """The most vivid color in the palette, for text tint and the tray ring."""
    best = palette[0]
    best_score = -1.0
    for c in palette:
        h = rgb_to_hsv(np.array(c))
        score = float(h[1] * 0.7 + h[2] * 0.3)
        if score > best_score:
            best, best_score = c, score
    return best


def build_lut(palette: list[tuple[float, float, float]], size: int = LUT_SIZE) -> np.ndarray:
    """A looping gradient (size, 3) float32 that visits every palette color."""
    cols = [np.array(c, dtype=np.float32) for c in palette] or [np.array(DEFAULT_PALETTE[0], np.float32)]
    if len(cols) == 1:
        base = rgb_to_hsv(cols[0])
        a = hsv_to_rgb(np.array([(base[0] + 0.04) % 1.0, base[1], base[2] * 0.85]))
        b = hsv_to_rgb(np.array([(base[0] - 0.04) % 1.0, min(1.0, base[1] * 1.1), base[2]]))
        cols = [cols[0], a.astype(np.float32), cols[0], b.astype(np.float32)]
    elif len(cols) == 2:
        cols = [cols[0], cols[1], cols[0], cols[1]]
    n = len(cols)
    pos = np.arange(size, dtype=np.float32) / size * n
    i0 = np.floor(pos).astype(int) % n
    i1 = (i0 + 1) % n
    f = pos - np.floor(pos)
    f = (1 - np.cos(f * np.pi)) * 0.5  # ease between colors
    c = np.stack(cols)
    lut = c[i0] * (1 - f)[:, None] + c[i1] * f[:, None]
    return lut.astype(np.float32)


def hex_to_rgb(s: str) -> tuple[float, float, float]:
    s = s.strip().lstrip("#")
    if len(s) != 6:
        return DEFAULT_PALETTE[0]
    try:
        return tuple(int(s[i:i + 2], 16) / 255.0 for i in (0, 2, 4))  # type: ignore
    except ValueError:
        return DEFAULT_PALETTE[0]
