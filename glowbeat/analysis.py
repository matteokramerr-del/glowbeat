"""Turns raw sound into loudness, bass and beat events.

Works on any sample rate and any block size. Everything here is plain
numpy so it can be tested away from Windows.
"""
from __future__ import annotations

import math
import threading
from collections import deque

import numpy as np


class BeatAnalyzer:
    WINDOW = 2048
    HOP = 512
    MIN_BEAT_GAP = 0.23      # seconds, caps detection at about 260 BPM
    SILENCE_DB = -62.0
    MID_WEIGHT = 0.1
    K_STD = 2.0
    REF_GATE = 0.6
    REF_HALF_LIFE = 4.0

    def __init__(self, sample_rate: int = 48000):
        self.lock = threading.Lock()
        self.reset(sample_rate)

    def reset(self, sample_rate: int) -> None:
        with self.lock:
            self.sr = int(sample_rate)
            self.buf = np.zeros(0, dtype=np.float32)
            self.win = np.hanning(self.WINDOW).astype(np.float32)
            freqs = np.fft.rfftfreq(self.WINDOW, 1.0 / self.sr)
            self.bass_bins = (freqs >= 35) & (freqs <= 170)
            self.mid_bins = (freqs > 170) & (freqs <= 2500)
            self.high_bins = (freqs > 2500) & (freqs <= 12000)
            self.prev_log = None
            hop_s = self.HOP / self.sr
            self.hop_s = hop_s
            n_hist = max(8, int(round(1.2 / hop_s)))
            self.flux_hist = deque(maxlen=n_hist)
            self.peak_db = -30.0
            self.band_peak = np.array([-30.0, -30.0, -30.0])
            self.samples_seen = 0
            # outputs, read by other threads
            self.level = 0.0
            self.bass = 0.0
            self.mid = 0.0
            self.high = 0.0
            self.loud_db = -100.0
            self.last_beat_time = -10.0   # stream time in seconds
            self.last_beat_strength = 0.0
            self.beat_count = 0
            self.beats: deque = deque(maxlen=64)  # (stream time, strength)
            self.last_flux = 0.0
            self.beat_ref = 0.05
            self.last_data_wall = 0.0

    @property
    def stream_time(self) -> float:
        return self.samples_seen / float(self.sr)

    def feed(self, mono: np.ndarray) -> None:
        """Add mono float samples (-1..1)."""
        if mono.size == 0:
            return
        with self.lock:
            self.buf = np.concatenate([self.buf, mono.astype(np.float32, copy=False)])
            while self.buf.size >= self.WINDOW:
                frame = self.buf[: self.WINDOW]
                self._analyze(frame)
                self.buf = self.buf[self.HOP:]
                self.samples_seen += self.HOP

    def _analyze(self, frame: np.ndarray) -> None:
        rms = float(np.sqrt(np.mean(frame * frame)) + 1e-12)
        loud_db = 20.0 * math.log10(rms)
        self.loud_db = loud_db
        dt = self.hop_s

        spec = np.abs(np.fft.rfft(frame * self.win)) + 1e-9
        band_e = np.array([
            float(np.mean(spec[self.bass_bins] ** 2)),
            float(np.mean(spec[self.mid_bins] ** 2)),
            float(np.mean(spec[self.high_bins] ** 2)),
        ]) + 1e-12
        band_db = 10.0 * np.log10(band_e)

        # Normalise against a slowly falling recent peak so quiet and loud
        # masters both use the full range.
        self.peak_db = max(loud_db, self.peak_db - 2.5 * dt)
        self.band_peak = np.maximum(band_db, self.band_peak - 2.5 * dt)
        if loud_db < self.SILENCE_DB:
            level = 0.0
            bands = np.zeros(3)
        else:
            level = min(1.0, max(0.0, (loud_db - (self.peak_db - 30.0)) / 30.0))
            bands = np.clip((band_db - (self.band_peak - 30.0)) / 30.0, 0.0, 1.0)
        self.level = level
        self.bass, self.mid, self.high = (float(b) for b in bands)

        # Onset strength: rise in log magnitude, mostly in the bass where kicks live.
        logspec = np.log1p(spec * 10.0)
        if self.prev_log is None:
            self.prev_log = logspec
            return
        diff = np.maximum(0.0, logspec - self.prev_log)
        self.prev_log = logspec
        bass_flux = float(np.mean(diff[self.bass_bins]))
        mid_flux = float(np.mean(diff[self.mid_bins]))
        flux = bass_flux + self.MID_WEIGHT * mid_flux
        self.last_flux = flux

        now = (self.samples_seen + self.WINDOW / 2) / self.sr
        # Reference for how big a real kick is in this song. It falls slowly so
        # a breakdown without drums lets softer hits through after a while.
        self.beat_ref = max(0.05, self.beat_ref * (0.5 ** (dt / self.REF_HALF_LIFE)))
        hist = self.flux_hist
        if len(hist) >= hist.maxlen // 2 and loud_db > self.SILENCE_DB:
            arr = np.fromiter(hist, dtype=np.float32)
            mean = float(arr.mean())
            std = float(arr.std())
            thresh = max(mean + self.K_STD * std + 0.02, self.REF_GATE * self.beat_ref)
            if flux > thresh and (now - self.last_beat_time) >= self.MIN_BEAT_GAP:
                self.beat_ref = max(self.beat_ref, flux)
                strength = min(1.0, max(0.2, flux / self.beat_ref))
                self.last_beat_time = now
                self.last_beat_strength = strength
                self.beat_count += 1
                self.beats.append((now, strength))
        hist.append(flux)

    def snapshot(self) -> dict:
        return {
            "level": self.level,
            "bass": self.bass,
            "mid": self.mid,
            "high": self.high,
            "loud_db": self.loud_db,
            "beat_count": self.beat_count,
            "last_beat_strength": self.last_beat_strength,
            "stream_time": self.stream_time,
        }


def to_mono(interleaved: np.ndarray, channels: int) -> np.ndarray:
    if channels <= 1:
        return interleaved.astype(np.float32, copy=False)
    n = interleaved.size // channels
    return interleaved[: n * channels].reshape(n, channels).mean(axis=1).astype(np.float32)
