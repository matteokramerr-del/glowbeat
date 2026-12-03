"""Synthetic music for testing the beat detector."""
import numpy as np

def make_track(sr=48000, seconds=24, bpm=120, seed=1, breakdown=(8.0, 12.0), quiet=(16.0, 24.0), quiet_gain=0.1):
    rng = np.random.default_rng(seed)
    n = int(sr * seconds)
    t = np.arange(n) / sr
    out = np.zeros(n, dtype=np.float64)
    beat = 60.0 / bpm
    kicks = []
    # pad and bass
    chord = [220.0, 277.18, 329.63, 440.0]
    for f in chord:
        out += 0.05 * np.sin(2 * np.pi * f * t + rng.uniform(0, 6))
    bass_notes = [55.0, 55.0, 73.42, 65.41]
    bar = 4 * beat
    for i in range(int(seconds / bar) + 1):
        f = bass_notes[i % 4]
        s0, s1 = int(i * bar * sr), min(n, int((i + 1) * bar * sr))
        tt = np.arange(s1 - s0) / sr
        out[s0:s1] += 0.22 * np.sin(2 * np.pi * f * tt) * (0.7 + 0.3 * np.exp(-tt / 0.5))
    k = 0
    while k * beat < seconds:
        bt = k * beat
        in_break = breakdown[0] <= bt < breakdown[1]
        s0 = int(bt * sr)
        if not in_break:
            L = int(0.35 * sr)
            tt = np.arange(min(L, n - s0)) / sr
            freq = 45 + 110 * np.exp(-tt / 0.03)
            phase = 2 * np.pi * np.cumsum(freq) / sr
            out[s0:s0 + tt.size] += 0.9 * np.sin(phase) * np.exp(-tt / 0.13)
            kicks.append(bt)
        if k % 2 == 1:  # snare
            L = int(0.2 * sr)
            m = min(L, n - s0)
            tt = np.arange(m) / sr
            out[s0:s0 + m] += 0.35 * rng.normal(0, 1, m) * np.exp(-tt / 0.06)
        for h in (0, 0.5):  # hats on eighths
            hs = int((bt + h * beat) * sr)
            m = min(int(0.05 * sr), n - hs)
            if m > 0:
                noise = rng.normal(0, 1, m)
                noise = np.diff(np.concatenate([[0], noise]))  # crude high pass
                out[hs:hs + m] += 0.08 * noise * np.exp(-np.arange(m) / sr / 0.015)
        k += 1
    g = np.ones(n)
    q0, q1 = int(quiet[0] * sr), int(quiet[1] * sr)
    g[q0:q1] = quiet_gain
    out *= g
    out /= max(1e-9, np.abs(out).max()) / 0.9
    return out.astype(np.float32), np.array(kicks)
