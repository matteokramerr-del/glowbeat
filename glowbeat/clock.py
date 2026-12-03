"""Keeps track of where the song is, so lyrics land on time.

Readings come from different places with different precision:
  * Apple Music's own progress bar (whole seconds, read several times a second)
  * Windows media timeline (exact when an app fills it in)
The clock runs on its own between readings and only corrects itself when a
reading proves it wrong.
"""
from __future__ import annotations

import time
from collections import deque


class PlaybackClock:
    SEEK_JUMP = 2.5   # seconds of disagreement that means the user seeked
    UI_LAG = 0.08     # Apple Music shows a new second a little after the song reaches it

    def __init__(self, now=time.monotonic):
        self._now = now
        self.anchor_pos = 0.0
        self.anchor_t = now()
        self.playing = False
        self.track_key = None
        self.known = False   # True once any reading has confirmed the position
        self._last_shown = None
        self._edges: deque = deque(maxlen=6)

    def position(self, at: float | None = None) -> float:
        t = self._now() if at is None else at
        if self.playing:
            return max(0.0, self.anchor_pos + (t - self.anchor_t))
        return max(0.0, self.anchor_pos)

    def _set(self, pos: float, t: float) -> None:
        self.anchor_pos = max(0.0, pos)
        self.anchor_t = t

    def new_track(self, key, playing: bool, start_pos: float = 0.0, at: float | None = None) -> None:
        t = self._now() if at is None else at
        self.track_key = key
        self.playing = playing
        self.known = False
        self._last_shown = None
        self._edges.clear()
        self._set(start_pos, t)

    def set_playing(self, playing: bool, at: float | None = None) -> None:
        t = self._now() if at is None else at
        if playing == self.playing:
            return
        pos = self.position(t)
        self.playing = playing
        self._set(pos, t)

    def observe_exact(self, pos: float, at: float | None = None, tolerance: float = 0.35) -> None:
        """A precise reading (for example from the Windows media timeline)."""
        t = self._now() if at is None else at
        if not self.known or abs(self.position(t) - pos) > tolerance:
            self._set(pos, t)
        self.known = True

    def observe_whole_seconds(self, shown: float, at: float | None = None) -> None:
        """A reading like '1:37': the song has reached at least 1:37, maybe a bit more.

        The counter only ever proves a lower bound, so the clock never falls behind
        it. The moment the counter ticks to a new second is the precise part: right
        then the song sits just past that second. Watching several ticks shows when
        the clock runs ahead, and it eases back by exactly that much. Older versions
        treated 'shown + 1' as a hard ceiling and kept pulling the clock back, which
        made lyrics land late.
        """
        t = self._now() if at is None else at
        cur = self.position(t)
        floor = shown + self.UI_LAG
        prev = self._last_shown
        self._last_shown = (shown, t)
        if not self.known or cur < shown - self.SEEK_JUMP or cur > shown + 1.0 + self.SEEK_JUMP:
            # first reading or a seek: start at the lower bound, the next tick refines it
            self._set(floor + 0.02, t)
            self._edges.clear()
            self.known = True
            return
        self.known = True
        if cur < floor:
            self._set(floor, t)   # we are behind what Apple Music already shows
            cur = floor
        if (self.playing and prev is not None and shown == prev[0] + 1 and 0.0 < t - prev[1] <= 0.75):
            # the counter just ticked: how far past the new second do we think we are?
            self._edges.append(cur - floor)
            if len(self._edges) >= 4:
                ahead = min(self._edges)
                if ahead > 0.06:
                    self._set(cur - (ahead - 0.03), t)
                    self._edges.clear()

    def observe_fraction(self, pos: float, resolution: float, at: float | None = None) -> None:
        """A reading with known uncertainty, such as progress bar fraction x song length."""
        t = self._now() if at is None else at
        cur = self.position(t)
        if not self.known or abs(cur - pos) > max(self.SEEK_JUMP, 2 * resolution):
            self._set(pos, t)
        elif abs(cur - pos) > resolution:
            # drift back toward the reading a bit
            self._set(cur + (pos - cur) * 0.3, t)
        self.known = True
