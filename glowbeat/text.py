"""Cleaning and comparing song titles and artist names."""
from __future__ import annotations

import re
import unicodedata

EM_DASH = "—"
_INVISIBLE = re.compile(r"[​-‏‪-‮⁠-⁤﻿]")
_BRACKETS = re.compile(r"\s*[\(\[][^\)\]]*(feat\.?|ft\.?|with |remaster|explicit|clean|live|version|edit|mono|stereo|deluxe|bonus|from )[^\)\]]*[\)\]]", re.I)
_DASH_SUFFIX = re.compile(r"\s+-\s+(.*remaster.*|.*version.*|.*mix.*|.*edit.*|live.*|mono|stereo|single)$", re.I)
_FEAT = re.compile(r"\s+(feat\.?|ft\.?|featuring)\s+.*$", re.I)
_ARTIST_SPLIT = re.compile(r"\s*(?:,|&| and | x | feat\.? | ft\.? | featuring | with )\s*", re.I)


def clean(s: str | None) -> str:
    if not s:
        return ""
    return _INVISIBLE.sub("", s).strip()


def simplify_title(title: str) -> str:
    t = clean(title)
    t = _BRACKETS.sub("", t)
    t = _DASH_SUFFIX.sub("", t)
    t = _FEAT.sub("", t)
    return t.strip() or clean(title)


def primary_artist(artist: str) -> str:
    a = clean(artist)
    parts = [p for p in _ARTIST_SPLIT.split(a) if p]
    return parts[0].strip() if parts else a


def norm(s: str) -> str:
    """Lowercase, no accents, no punctuation, single spaces."""
    s = unicodedata.normalize("NFKD", clean(s))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.lower().replace("&", " and ")
    s = re.sub(r"[^\w\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def similarity(a: str, b: str) -> float:
    """0..1 token overlap score, robust to word order and extra words."""
    na, nb = norm(a), norm(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ta, tb = set(na.split()), set(nb.split())
    inter = len(ta & tb)
    score = inter / max(len(ta), len(tb))
    if na in nb or nb in na:
        score = max(score, 0.8)
    return score


def split_apple_music_subtitle(artist_field: str, album_field: str = "") -> tuple[str, str]:
    """Apple Music for Windows reports 'Artist — Album' in one field.

    Classical tracks look like 'By Composer — Performer — Album'.
    Returns (artist, album).
    """
    artist_field = clean(artist_field)
    album_field = clean(album_field)
    sep = f" {EM_DASH} "
    if sep not in artist_field:
        return artist_field, album_field
    parts = [p.strip() for p in artist_field.split(sep)]
    if parts[0].startswith("By ") and len(parts) >= 3:
        artist, album = parts[1], sep.join(parts[2:])
    else:
        artist, album = parts[0], sep.join(parts[1:])
    if album_field and album_field != artist_field:
        album = album_field
    return artist, album
