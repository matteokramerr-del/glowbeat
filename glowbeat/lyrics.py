"""Synced lyrics: LRC parsing, picking the right line, and fetching from LRCLIB."""
from __future__ import annotations

import bisect
import json
import re
import threading
from dataclasses import dataclass, field

from . import log, net
from .paths import lyrics_cache_file
from .text import norm, primary_artist, similarity, simplify_title

_log = log.get("lyrics")

LRCLIB = "https://lrclib.net/api"
_STAMP = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")
_WORD_STAMP = re.compile(r"<\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?>")
_OFFSET = re.compile(r"\[offset:\s*([+-]?\d+)\s*\]", re.I)


@dataclass
class Lyrics:
    times: list = field(default_factory=list)   # seconds, sorted
    lines: list = field(default_factory=list)   # text, same length as times
    instrumental: bool = False
    source: str = ""
    duration: float | None = None

    @property
    def empty(self) -> bool:
        return not self.times

    def index_at(self, pos: float) -> int:
        """Index of the line being sung at pos seconds, or -1 before the first line."""
        return bisect.bisect_right(self.times, pos) - 1


def parse_lrc(text: str) -> Lyrics:
    offset = 0.0
    m = _OFFSET.search(text or "")
    if m:
        # LRC offset: positive means lyrics appear sooner
        offset = int(m.group(1)) / 1000.0
    entries = []
    for raw in (text or "").splitlines():
        stamps = list(_STAMP.finditer(raw))
        if not stamps:
            continue
        # text after the last leading stamp
        line = raw[stamps[-1].end():] if stamps[0].start() == 0 else raw
        line = _STAMP.sub("", line)
        line = _WORD_STAMP.sub("", line).strip()
        for st in stamps:
            mm, ss, frac = st.group(1), st.group(2), st.group(3)
            t = int(mm) * 60 + int(ss)
            if frac:
                t += int(frac) / (10 ** len(frac))
            entries.append((max(0.0, t - offset), line))
    entries.sort(key=lambda e: e[0])
    # merge duplicate times, keep the non empty text
    times, lines = [], []
    for t, line in entries:
        if times and abs(t - times[-1]) < 1e-3:
            if line and not lines[-1]:
                lines[-1] = line
            continue
        times.append(t)
        lines.append(line)
    return Lyrics(times=times, lines=lines)


def _score(item: dict, title: str, artist: str, duration: float | None) -> float:
    if not item.get("syncedLyrics") and not item.get("instrumental"):
        return -1.0
    ts = similarity(item.get("trackName", ""), title)
    ts = max(ts, similarity(simplify_title(item.get("trackName", "")), simplify_title(title)))
    as_ = similarity(item.get("artistName", ""), artist)
    as_ = max(as_, similarity(primary_artist(item.get("artistName", "")), primary_artist(artist)))
    if ts < 0.5 or as_ < 0.34:
        return -1.0
    score = ts * 2.0 + as_
    if duration and item.get("duration"):
        diff = abs(float(item["duration"]) - duration)
        if diff > 8:
            return -1.0
        score += max(0.0, 1.0 - diff / 8.0)
    if item.get("syncedLyrics"):
        score += 0.5
    return score


def pick_best(items: list, title: str, artist: str, duration: float | None) -> dict | None:
    best, best_score = None, 0.0
    for it in items or []:
        if not isinstance(it, dict):
            continue
        s = _score(it, title, artist, duration)
        if s > best_score:
            best, best_score = it, s
    return best


def _to_lyrics(item: dict) -> Lyrics:
    dur = item.get("duration")
    dur = float(dur) if isinstance(dur, (int, float)) and dur > 0 else None
    if item.get("syncedLyrics"):
        ly = parse_lrc(item["syncedLyrics"])
        ly.source = f"lrclib:{item.get('id')}"
        ly.duration = dur
        return ly
    if item.get("instrumental"):
        return Lyrics(instrumental=True, source=f"lrclib:{item.get('id')}", duration=dur)
    return Lyrics()


class LyricsProvider:
    """Looks up synced lyrics, with a small cache on disk."""

    MAX_CACHE = 400

    def __init__(self, get_json=net.get_json):
        self._get_json = get_json
        self._lock = threading.Lock()
        self._cache = self._load_cache()

    @staticmethod
    def key(title: str, artist: str) -> str:
        return f"{norm(artist)}|{norm(title)}"

    def _load_cache(self) -> dict:
        try:
            with open(lyrics_cache_file(), "r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_cache(self) -> None:
        try:
            with self._lock:
                items = list(self._cache.items())[-self.MAX_CACHE:]
                self._cache = dict(items)
                data = json.dumps(self._cache)
            with open(lyrics_cache_file(), "w", encoding="utf-8") as f:
                f.write(data)
        except Exception as e:
            _log.debug("lyrics cache save failed: %s", e)

    def fetch(self, title: str, artist: str, album: str = "", duration: float | None = None) -> Lyrics:
        k = self.key(title, artist)
        with self._lock:
            cached = self._cache.get(k)
        if cached is not None:
            if cached.get("none"):
                return Lyrics()
            return _to_lyrics(cached)
        item = None
        try:
            item = self._lookup(title, artist, album, duration)
        except Exception as e:
            _log.info("lyrics lookup failed for %s / %s: %s", artist, title, e)
            return Lyrics()  # network problem: do not cache, try again next time
        with self._lock:
            if item:
                self._cache[k] = {key: item.get(key) for key in ("id", "trackName", "artistName", "duration", "syncedLyrics", "instrumental")}
            else:
                self._cache[k] = {"none": True}
        self._save_cache()
        return _to_lyrics(item) if item else Lyrics()

    def _lookup(self, title: str, artist: str, album: str, duration: float | None) -> dict | None:
        tries = []
        if album and duration:
            try:
                item = self._get_json(f"{LRCLIB}/get", {
                    "track_name": title, "artist_name": artist,
                    "album_name": album, "duration": int(round(duration)),
                })
                if isinstance(item, dict) and (item.get("syncedLyrics") or item.get("instrumental")):
                    if _score(item, title, artist, duration) > 0:
                        return item
            except net.HttpError as e:
                if e.status != 404:
                    raise
        simple_t = simplify_title(title)
        main_a = primary_artist(artist)
        tries.append({"track_name": title, "artist_name": artist})
        if simple_t != title or main_a != artist:
            tries.append({"track_name": simple_t, "artist_name": main_a})
        tries.append({"q": f"{main_a} {simple_t}"})
        seen = set()
        for params in tries:
            key = tuple(sorted(params.items()))
            if key in seen:
                continue
            seen.add(key)
            items = self._get_json(f"{LRCLIB}/search", params)
            best = pick_best(items if isinstance(items, list) else [], title, artist, duration)
            if best:
                return best
        return None
