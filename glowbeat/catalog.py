"""Apple's public iTunes Search API: album art and song length when Windows doesn't give them."""
from __future__ import annotations

from dataclasses import dataclass

from . import log, net
from .text import clean, norm, primary_artist, similarity, simplify_title

_log = log.get("catalog")

SEARCH = "https://itunes.apple.com/search"
LOOKUP = "https://itunes.apple.com/lookup"


@dataclass
class CatalogHit:
    title: str
    artist: str
    album: str
    duration: float | None
    artwork_url: str | None
    track_id: int = 0
    collection_id: int = 0
    track_number: int = 0
    disc_number: int = 1
    url: str | None = None
    artist_id: int = 0


@dataclass
class AlbumTrack:
    title: str
    artist: str
    album: str
    track_number: int
    disc_number: int
    artwork_url: str | None
    url: str | None
    track_id: int = 0


def art_size(url: str | None, px: int) -> str | None:
    """The same cover at another size (Apple's artwork links carry the size in the name)."""
    if not url:
        return None
    for s in ("100x100bb", "600x600bb", "400x400bb", "60x60bb", "30x30bb"):
        if s in url:
            return url.replace(s, f"{px}x{px}bb")
    return url


def album_tracks(collection_id: int, get_json=net.get_json, country: str = "US") -> list[AlbumTrack]:
    """Every song on an album in play order."""
    if not collection_id:
        return []
    data = get_json(LOOKUP, {"id": collection_id, "entity": "song", "country": country, "limit": 200})
    results = data.get("results", []) if isinstance(data, dict) else []
    out = []
    for r in results:
        if r.get("wrapperType") != "track" or r.get("kind") not in ("song", None):
            continue
        out.append(AlbumTrack(title=r.get("trackName", ""), artist=r.get("artistName", ""),
                              album=r.get("collectionName", ""), track_number=int(r.get("trackNumber") or 0),
                              disc_number=int(r.get("discNumber") or 1), artwork_url=r.get("artworkUrl100"),
                              url=r.get("trackViewUrl"), track_id=int(r.get("trackId") or 0)))
    out.sort(key=lambda t: (t.disc_number, t.track_number))
    return out


def search_song(title: str, artist: str, album: str = "", get_json=net.get_json, country: str = "US") -> CatalogHit | None:
    """Find the song in Apple's catalog. Tries the full artist name first, so names with a comma
    in them ("Tyler, The Creator") aren't cut down to their first word."""
    names = [n for n in dict.fromkeys([clean(artist), primary_artist(artist)]) if n] or [""]
    tried = []
    for name in names:
        hit = _search_song_once(title, artist, album, name, get_json, country, tried)
        if hit is not None:
            return hit
    # nothing matched: say what Apple sent back, so an empty search is never silent
    _log.info("song search found no match for %s / %s: %s", artist, title, " | ".join(tried) or "no search made")
    return None


def _search_song_once(title, artist, album, name, get_json, country, tried=None) -> CatalogHit | None:
    term = f"{name} {simplify_title(title)}".strip()
    if not term:
        return None
    data = get_json(SEARCH, {"term": term, "media": "music", "entity": "song", "limit": 25, "country": country})
    results = data.get("results", []) if isinstance(data, dict) else []
    if tried is not None:
        top = ", ".join(f"{r.get('trackName', '?')} by {r.get('artistName', '?')}" for r in results[:5])
        tried.append(f"{term!r} gave {len(results)} songs ({top})" if results else f"{term!r} gave 0 songs")
    best, best_score = None, 0.0
    for r in results:
        ts = max(similarity(r.get("trackName", ""), title),
                 similarity(simplify_title(r.get("trackName", "")), simplify_title(title)))
        as_ = max(similarity(r.get("artistName", ""), artist),
                  similarity(primary_artist(r.get("artistName", "")), primary_artist(artist)))
        if norm(r.get("artistName", "")) == norm(artist):
            as_ = max(as_, 1.0)
        if ts < 0.5 or as_ < 0.34:
            continue
        score = 2 * ts + as_
        if album:
            score += 0.5 * similarity(r.get("collectionName", ""), album)
        if score > best_score:
            best, best_score = r, score
    if not best:
        return None
    art = best.get("artworkUrl100")
    if art:
        art = art.replace("100x100bb", "600x600bb")
    dur = best.get("trackTimeMillis")
    return CatalogHit(
        title=best.get("trackName", title),
        artist=best.get("artistName", artist),
        album=best.get("collectionName", album),
        duration=(dur / 1000.0) if dur else None,
        artwork_url=art,
        track_id=int(best.get("trackId") or 0),
        collection_id=int(best.get("collectionId") or 0),
        track_number=int(best.get("trackNumber") or 0),
        disc_number=int(best.get("discNumber") or 1),
        url=best.get("trackViewUrl"),
        artist_id=int(best.get("artistId") or 0),
    )


def fetch_artwork(url: str) -> bytes | None:
    try:
        return net.get_bytes(url, timeout=8.0)
    except Exception as e:
        _log.info("artwork download failed: %s", e)
        return None


@dataclass
class Album:
    title: str
    year: str
    artwork_url: str | None
    url: str | None
    collection_id: int = 0
    artist_id: int = 0


def artist_id_of(albums: list) -> int:
    """Apple's artist number shared by most of these albums, or 0."""
    counts: dict[int, int] = {}
    for a in albums:
        if getattr(a, "artist_id", 0):
            counts[a.artist_id] = counts.get(a.artist_id, 0) + 1
    return max(counts, key=counts.get) if counts else 0


def _albums_from(results: list, keep) -> list[Album]:
    seen = set()
    albums = []
    for r in results:
        if r.get("wrapperType") not in (None, "collection") or not keep(r):
            continue
        name = r.get("collectionName", "")
        key = norm(simplify_title(name.replace(" - Single", "").replace(" - EP", "")))
        if not name or key in seen:
            continue   # the clean and explicit versions of one album show once
        seen.add(key)
        art = r.get("artworkUrl100")
        if art:
            art = art.replace("100x100bb", "400x400bb")
        albums.append(Album(title=name, year=(r.get("releaseDate") or "")[:4], artwork_url=art,
                            url=r.get("collectionViewUrl"), collection_id=int(r.get("collectionId") or 0),
                            artist_id=int(r.get("artistId") or 0)))
    albums.sort(key=lambda a: a.year, reverse=True)
    return albums


def albums_by_artist_id(artist_id: int, get_json=net.get_json, country: str = "US", limit: int = 30) -> list[Album]:
    """Every album and single by exactly this artist, newest first. Uses Apple's artist number,
    so other artists with a similar name never sneak in."""
    if not artist_id:
        return []
    data = get_json(LOOKUP, {"id": artist_id, "entity": "album", "limit": 200, "country": country})
    results = data.get("results", []) if isinstance(data, dict) else []
    return _albums_from(results, lambda r: int(r.get("artistId") or 0) == artist_id)[:limit]


def artist_albums(artist: str, get_json=net.get_json, country: str = "US", limit: int = 30) -> list[Album]:
    """The artist's albums found by name, newest first. Only albums credited to that exact name count."""
    name = clean(artist)
    if not name:
        return []
    data = get_json(SEARCH, {"term": name, "media": "music", "entity": "album", "attribute": "artistTerm",
                             "limit": 120, "country": country})
    results = data.get("results", []) if isinstance(data, dict) else []
    want = norm(name)
    return _albums_from(results, lambda r: norm(r.get("artistName", "")) == want)[:limit]


def current_album_index(albums: list, album: str) -> int:
    """Where the playing album sits in the list, or -1."""
    want = norm(simplify_title(album or ""))
    if not want:
        return -1
    for i, a in enumerate(albums):
        if norm(simplify_title(a.title.replace(" - Single", "").replace(" - EP", ""))) == want:
            return i
    for i, a in enumerate(albums):
        t = norm(a.title)
        if t.startswith(want) or want.startswith(t):
            return i
    return -1
