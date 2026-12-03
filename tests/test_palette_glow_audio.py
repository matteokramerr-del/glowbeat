import collections
import time

import numpy as np
import pytest

from glowbeat.analysis import BeatAnalyzer, to_mono
from glowbeat.glow import FrameParams, ScreenGlow
from glowbeat.palette import LUT_SIZE, accent_color, build_lut, extract_palette, rgb_to_hsv
from synth import make_track


# ---------------------------------------------------------------- palette
def _img(colors_and_shares, size=64):
    img = np.zeros((size, size, 3), np.uint8)
    rows = 0
    for (r, g, b), share in colors_and_shares:
        n = int(round(size * share))
        img[rows:rows + n] = (r, g, b)
        rows += n
    img[rows:] = colors_and_shares[-1][0]
    return img


def _hue(c):
    return float(rgb_to_hsv(np.array(c))[0])


def test_palette_picks_cover_colors():
    img = _img([((200, 30, 40), 0.5), ((20, 60, 200), 0.3), ((10, 10, 10), 0.2)])
    pal = extract_palette(img)
    hues = sorted(_hue(c) for c in pal)
    assert len(pal) >= 2
    assert any(h < 0.03 or h > 0.95 for h in hues), hues     # red
    assert any(0.58 < h < 0.7 for h in hues), hues           # blue
    for c in pal:  # bright enough to glow
        assert max(c) >= 0.8


def test_palette_black_and_white_cover_is_silver():
    img = _img([((240, 240, 240), 0.4), ((30, 30, 30), 0.6)])
    pal = extract_palette(img)
    for c in pal:
        h = rgb_to_hsv(np.array(c))
        assert h[1] < 0.15 and h[2] >= 0.8


def test_palette_dark_cover_with_small_accent():
    img = np.full((64, 64, 3), 8, np.uint8)
    img[28:36, 28:36] = (255, 180, 0)  # small orange logo
    pal = extract_palette(img)
    assert any(0.05 < _hue(c) < 0.15 for c in pal), pal


def test_palette_empty_and_lut():
    assert extract_palette(np.zeros((0, 0, 3), np.uint8))
    for pal in ([(1, 0, 0)], [(1, 0, 0), (0, 0, 1)], [(1, 0, 0), (0, 1, 0), (0, 0, 1)]):
        lut = build_lut(pal)
        assert lut.shape == (LUT_SIZE, 3)
        assert lut.min() >= 0 and lut.max() <= 1.0001
        # loops without a jump
        assert np.abs(lut[0] - lut[-1]).max() < 0.05
    assert accent_color([(0.5, 0.5, 0.5), (1.0, 0.2, 0.1)]) == (1.0, 0.2, 0.1)


# ---------------------------------------------------------------- glow geometry
def _alpha_map(g: ScreenGlow, p: FrameParams, lut):
    """Full screen alpha at grid resolution, assembled from the four strips."""
    gr = g.grid
    H, W = int(np.ceil(g.H / gr)), int(np.ceil(g.W / gr))
    full = np.full((H, W), -1.0)
    for st in g.strips:
        out = g.render_strip(st, p, lut)
        ys = ((st.y + (np.arange(st.lh) + 0.5) * st.h / st.lh) // gr).astype(int)
        xs = ((st.x + (np.arange(st.lw) + 0.5) * st.w / st.lw) // gr).astype(int)
        full[np.ix_(ys, xs)] = out[..., 3] / 255.0
    return full


@pytest.mark.parametrize("W,H", [(1920, 1080), (2560, 1440), (1366, 768), (1080, 1920)])
def test_glow_has_no_seams_and_is_premultiplied(W, H):
    g = ScreenGlow(W, H, band=160, placement="all")
    lut = build_lut([(1, 0.2, 0.3), (0.2, 0.4, 1)])
    p = FrameParams(thickness=80, intensity=1.0, phase=0.3, style="glow")
    a = _alpha_map(g, p, lut)
    band_cells = g.band // g.grid
    # brightest at the very edge, fading inward
    assert a[a.shape[0] // 2, 0] > 0.9
    assert a[a.shape[0] // 2, band_cells - 1] < 0.05
    # continuity: neighbouring cells along the strip joins never jump
    edge_rows = a[: band_cells + 3, : band_cells + 3]
    valid = edge_rows >= 0
    dy = np.abs(np.diff(edge_rows, axis=0))[valid[1:] & valid[:-1]]
    dx = np.abs(np.diff(edge_rows, axis=1))[valid[:, 1:] & valid[:, :-1]]
    assert dy.max() < 0.12 and dx.max() < 0.12
    for st in g.strips:
        out = g.render_strip(st, p, lut)
        assert (out[..., :3].max(axis=-1).astype(int) <= out[..., 3].astype(int) + 1).all(), "colors must not exceed alpha"


@pytest.mark.parametrize("style", ["glow", "neon", "pulse", "waves", "aurora"])
@pytest.mark.parametrize("placement", ["all", "bottom", "top", "sides", "corners"])
def test_every_style_and_placement_renders(style, placement):
    g = ScreenGlow(1920, 1080, band=150, placement=placement)
    lut = build_lut([(1, 0.5, 0.2)])
    p = FrameParams(thickness=70, intensity=0.9, phase=0.7, wave_phase=3.3, energy=0.6, pulse=0.8,
                    bass=0.5, time=12.0, style=style)
    total = 0
    for st in g.strips:
        out = g.render_strip(st, p, lut)
        assert out.dtype == np.uint8 and out.shape == (st.lh, st.lw, 4)
        if st.active:
            total += int(out[..., 3].sum())
    assert total > 0
    active = {st.name for st in g.strips if st.active}
    if placement == "bottom":
        assert "top" not in active and "bottom" in active
    if placement == "top":
        assert "bottom" not in active and "top" in active


def test_zero_intensity_is_blank():
    g = ScreenGlow(1920, 1080, band=150)
    lut = build_lut([(1, 1, 1)])
    for st in g.strips:
        assert g.render_strip(st, FrameParams(intensity=0.0), lut).max() == 0


def test_glow_frame_is_fast():
    """4K screen, all strips, must render well inside a 60 fps frame."""
    g = ScreenGlow(3840, 2160, band=int(220 * 1.9 + 24))
    lut = build_lut([(1, 0.2, 0.3), (0.2, 0.4, 1)])
    p = FrameParams(thickness=150, intensity=1.0, style="aurora", time=5)
    for st in g.strips:
        g.render_strip(st, p, lut)
    t0 = time.perf_counter()
    n = 30
    for i in range(n):
        p.phase = i / n
        for st in g.strips:
            g.render_strip(st, p, lut)
    ms = (time.perf_counter() - t0) / n * 1000
    print(f"4K aurora frame: {ms:.2f} ms")
    # GitHub's shared Mac machines (the Intel ones above all) are several times slower than a real PC,
    # so there it only has to fit a 30 fps frame
    import os
    assert ms < (30.0 if os.environ.get("GITHUB_ACTIONS") else 5.0)


# ---------------------------------------------------------------- audio
def _run(x, sr=48000, block=441):
    a = BeatAnalyzer(sr)
    a.beats = collections.deque(maxlen=100000)
    levels = []
    for i in range(0, x.size, block):
        a.feed(x[i:i + block])
        levels.append(a.level)
    return a, np.array([b[0] for b in a.beats]), np.array(levels)


@pytest.mark.parametrize("bpm", [85, 120, 140, 174])
def test_beats_found_on_the_kick(bpm):
    x, kicks = make_track(bpm=bpm, breakdown=(100, 101))  # no breakdown
    _, det, _ = _run(x)
    hits = sum(1 for k in kicks if det.size and np.min(np.abs(det - k)) < 0.07)
    false = sum(1 for d in det if np.min(np.abs(kicks - d)) >= 0.07)
    assert hits / len(kicks) > 0.9, (hits, len(kicks))
    assert false <= max(2, len(kicks) * 0.05), false


def test_beats_work_at_44100_and_odd_block_sizes():
    x, kicks = make_track(sr=44100, bpm=128, breakdown=(100, 101))
    a = BeatAnalyzer(44100)
    a.beats = collections.deque(maxlen=100000)
    rng = np.random.default_rng(3)
    i = 0
    while i < x.size:
        n = int(rng.integers(64, 3000))
        a.feed(x[i:i + n])
        i += n
    det = np.array([b[0] for b in a.beats])
    hits = sum(1 for k in kicks if np.min(np.abs(det - k)) < 0.07)
    assert hits / len(kicks) > 0.9


def test_silence_gives_no_light_and_no_beats():
    a, det, levels = _run(np.zeros(48000 * 3, np.float32))
    assert det.size == 0 and levels.max() == 0.0
    noise = (np.random.default_rng(0).normal(0, 1e-5, 48000 * 2)).astype(np.float32)  # hiss well below -62 dB
    a, det, levels = _run(noise)
    assert det.size == 0 and levels.max() == 0.0


def test_quiet_master_still_uses_full_range():
    x, _ = make_track(bpm=120, breakdown=(100, 101), quiet=(100, 101))
    _, _, loud = _run(x)
    _, _, quiet = _run(x * 0.05)  # about 26 dB quieter
    assert quiet[len(quiet) // 2:].max() > 0.8
    assert abs(np.median(loud[len(loud) // 2:]) - np.median(quiet[len(quiet) // 2:])) < 0.15


def test_to_mono():
    st = np.array([1, -1, 0.5, 0.5, 0.2], np.float32)  # odd sample is dropped
    assert np.allclose(to_mono(st, 2), [0.0, 0.5])
    six = np.ones(12, np.float32)
    assert np.allclose(to_mono(six, 6), [1, 1])
