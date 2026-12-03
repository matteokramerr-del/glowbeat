"""Covers for songs that arrive as text only (Apple Music's Playing Next list).

Each song is looked up once in Apple's catalog. Found covers are saved to a small JSON file
so they survive restarts. Songs the catalog doesn't know are remembered for this run only,
so a lookup that failed on a bad connection is tried again next time Glowbeat starts.
"""
from __future__ import annotations

import json
import os
import threading

from . import catalog, log
from .text import norm, primary_artist

_log = log.get("artlookup")


def song_key(title: str, artist: str) -> str:
    return f"{norm(primary_artist(artist))}|{norm(title)}"


def artist_album_list(artist: str) -> list:
    """Every album by the artist, found through Apple's artist number (the name search alone misses many)."""
    named = catalog.artist_albums(artist)
    aid = catalog.artist_id_of(named)
    full = catalog.albums_by_artist_id(aid, limit=200) if aid else []
    return full or named


class CoverLookup:
    MAX = 2000           # saved covers kept, oldest dropped first
    SIZE = 120           # px of the cover link that gets saved

    def __init__(self, path: str | os.PathLike | None = None, search=None, albums_for=None):
        self.path = path
        self.search = search or catalog.search_song
        self.albums_for = albums_for or artist_album_list
        self._artist_albums: dict[str, list] = {}   # artist -> their albums, fetched once per run
        self.found: dict[str, str] = {}      # song key -> cover link, saved
        self.missing: set[str] = set()       # not in the catalog, this run only
        self.pending: set[str] = set()       # being looked up right now
        self.lookups = 0                     # catalog searches made, for the log and tests
        self._lock = threading.Lock()
        if path:
            self._load()

    def _load(self) -> None:
        try:
            with open(self.path, encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                self.found = {str(k): str(v) for k, v in raw.items() if isinstance(v, str) and v}
        except FileNotFoundError:
            pass
        except Exception as e:
            _log.info("cover cache unreadable, starting fresh: %s", e)

    def _save(self) -> None:
        if not self.path:
            return
        tmp = f"{self.path}.tmp"
        try:
            with self._lock:
                data = dict(list(self.found.items())[-self.MAX:])
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, self.path)
        except OSError as e:
            _log.info("could not save the cover cache: %s", e)

    def known(self, title: str, artist: str) -> str | None:
        """The cover link if it is already known, else None."""
        return self.found.get(song_key(title, artist))

    def needs_lookup(self, title: str, artist: str) -> bool:
        k = song_key(title, artist)
        with self._lock:
            return not (k in self.found or k in self.missing or k in self.pending)

    def claim(self, title: str, artist: str) -> bool:
        """Marks the song as being looked up. False when it already is, or the answer is known."""
        k = song_key(title, artist)
        with self._lock:
            if k in self.found or k in self.missing or k in self.pending:
                return False
            self.pending.add(k)
            return True

    def lookup(self, title: str, artist: str, album: str = "") -> str | None:
        """Ask the catalog (call from a worker thread after claim). Returns the cover link or None."""
        k = song_key(title, artist)
        url = None
        try:
            self.lookups += 1
            hit = self.search(title, artist, album)
            if hit is not None and getattr(hit, "artwork_url", None):
                url = catalog.art_size(hit.artwork_url, self.SIZE)
            elif album:
                # Apple's song search misses many songs, but the artist's own album list has the album
                url = self._album_cover(artist, album)
        except Exception as e:
            _log.info("cover lookup for %s / %s failed: %s", artist, title, e)
            with self._lock:
                self.pending.discard(k)
            return None      # a network error is not "missing", so it can be tried again later
        with self._lock:
            self.pending.discard(k)
            if url:
                self.found.pop(k, None)
                self.found[k] = url
            else:
                self.missing.add(k)
        if url:
            self._save()
        return url

    def _album_cover(self, artist: str, album: str) -> str | None:
        k = norm(artist)
        with self._lock:
            albums = self._artist_albums.get(k)
        if albums is None:
            albums = list(self.albums_for(artist) or [])
            with self._lock:
                self._artist_albums[k] = albums
        i = catalog.current_album_index(albums, album)
        if i < 0 or not getattr(albums[i], "artwork_url", None):
            return None
        return catalog.art_size(albums[i].artwork_url, self.SIZE)

    def fill(self, items) -> int:
        """Puts known cover links on queue items that have none. Returns how many it filled."""
        n = 0
        for it in items:
            if not it.art_url:
                url = self.known(it.title, it.artist)
                if url:
                    it.art_url = url
                    n += 1
        return n
