"""Continue Playing: what plays next and what played before.

Apple Music for Windows has no way to ask for its queue, so the list comes from the
best source available, in this order:
  1. Apple Music's own Playing Next list, read from its window when it is there.
  2. The rest of the album, when the album is clearly playing in order.
  3. Songs Glowbeat saw play, newest first (kept between runs).
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass, field

from . import log
from .text import norm, primary_artist

_log = log.get("upnext")


@dataclass
class QueueItem:
    title: str
    artist: str
    album: str = ""
    art_url: str | None = None
    url: str | None = None


@dataclass
class HistoryEntry:
    title: str
    artist: str
    album: str = ""
    art_url: str | None = None
    url: str | None = None
    collection_id: int = 0
    track_number: int = 0
    disc_number: int = 1
    at: float = field(default_factory=time.time)

    def key(self) -> tuple:
        return (norm(self.title), norm(primary_artist(self.artist)))

    def item(self) -> QueueItem:
        return QueueItem(self.title, self.artist, self.album, self.art_url, self.url)


class History:
    MAX = 60

    def __init__(self, path: str | os.PathLike | None = None):
        self.path = path
        self.entries: list[HistoryEntry] = []
        self.session: list[tuple] = []   # keys played since Glowbeat started, oldest first
        if path:
            self._load()

    def _load(self) -> None:
        try:
            with open(self.path, encoding="utf-8") as f:
                raw = json.load(f)
            names = set(HistoryEntry.__dataclass_fields__)
            self.entries = [HistoryEntry(**{k: v for k, v in e.items() if k in names}) for e in raw][-self.MAX:]
        except FileNotFoundError:
            pass
        except Exception as e:
            _log.info("history unreadable, starting fresh: %s", e)

    def _save(self) -> None:
        if not self.path:
            return
        tmp = f"{self.path}.tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump([asdict(e) for e in self.entries], f, ensure_ascii=False)
            os.replace(tmp, self.path)
        except OSError as e:
            _log.info("could not save history: %s", e)

    def add(self, e: HistoryEntry) -> None:
        """Record the song now playing (or fill in details for it)."""
        if self.entries and self.entries[-1].key() == e.key():
            last = self.entries[-1]
            for k in ("album", "art_url", "url", "collection_id", "track_number", "disc_number"):
                if getattr(e, k) and not getattr(last, k):
                    setattr(last, k, getattr(e, k))
        else:
            self.entries.append(e)
            del self.entries[:-self.MAX]
            if not self.session or self.session[-1] != e.key():
                self.session.append(e.key())
        self._save()

    def current(self) -> HistoryEntry | None:
        return self.entries[-1] if self.entries else None

    def recent(self, n: int = 30) -> list[HistoryEntry]:
        """Songs before the current one, newest first, each song once."""
        out, seen = [], set()
        cur = self.current()
        if cur is not None:
            seen.add(cur.key())
        for e in reversed(self.entries[:-1]):
            if e.key() in seen or not e.artist or e.title.strip().lower() == "not playing":
                continue
            seen.add(e.key())
            out.append(e)
            if len(out) >= n:
                break
        return out

    def steps_back(self, e: HistoryEntry) -> int | None:
        """How many songs back Apple Music would have to go to reach e, if it played this session.
        None when it is out of reach (an earlier run, or too far back to step through)."""
        keys = self.session
        if len(keys) < 2:
            return None
        for steps, k in enumerate(reversed(keys[:-1]), start=1):
            if k == e.key():
                return steps if steps <= 12 else None
        return None

    def album_in_order(self) -> bool:
        """True when the last two songs are neighbours on the same album, so the album is playing through."""
        if len(self.entries) < 2 or len(self.session) < 2:
            return False
        cur, prev = self.entries[-1], self.entries[-2]
        if not cur.collection_id or cur.collection_id != prev.collection_id:
            return False
        if cur.disc_number == prev.disc_number:
            return cur.track_number == prev.track_number + 1
        return cur.disc_number == prev.disc_number + 1 and cur.track_number == 1


def album_up_next(tracks, title: str, track_number: int = 0, disc_number: int = 1, limit: int = 30) -> list[QueueItem]:
    """The songs after the current one on its album."""
    idx = -1
    for i, t in enumerate(tracks):
        if track_number and t.track_number == track_number and t.disc_number == disc_number:
            idx = i
            break
    if idx < 0:
        for i, t in enumerate(tracks):
            if norm(t.title) == norm(title):
                idx = i
                break
    if idx < 0:
        return []
    return [QueueItem(t.title, t.artist, t.album, t.artwork_url, t.url) for t in tracks[idx + 1: idx + 1 + limit]]


def queue_from_rows(rows: list[list[str]], current_title: str) -> list[QueueItem]:
    """Turn the text of Apple Music's Playing Next rows into songs after the current one."""
    from .text import split_apple_music_subtitle
    items = []
    cur = norm(current_title)
    start = 0
    for i, r in enumerate(rows):
        if r and cur and norm(r[0]) == cur:
            start = i + 1
    for r in rows[start:]:
        parts = [p.strip() for p in r if p and p.strip()]
        if not parts:
            continue
        title = parts[0]
        artist, album = "", ""
        if len(parts) > 1:
            artist, album = split_apple_music_subtitle(parts[1])
        items.append(QueueItem(title, artist, album))
    return items
