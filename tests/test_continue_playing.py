"""The queue: history, album order, Apple Music's queue rows, the queue panel and Up Next covers."""
import json

from PySide6.QtGui import QColor, QImage

from glowbeat import catalog
from glowbeat.artlookup import CoverLookup, song_key
from glowbeat.main_window import MainWindow
from glowbeat.upnext import History, HistoryEntry, QueueItem, album_up_next, queue_from_rows


def entry(title, n=0, cid=0, artist="Tory Lanez"):
    return HistoryEntry(title=title, artist=artist, collection_id=cid, track_number=n)


def test_history_recent_and_steps_back(tmp_path):
    h = History(tmp_path / "h.json")
    for t in ("A", "B", "C", "B", "D"):
        h.add(entry(t))
    assert [e.title for e in h.recent()] == ["B", "C", "A"]
    assert h.steps_back(h.recent()[0]) == 1          # the song right before
    assert h.steps_back(h.recent()[1]) == 2          # C
    again = History(tmp_path / "h.json")             # kept between runs
    assert [e.title for e in again.recent()] == ["B", "C", "A"]
    assert again.steps_back(again.recent()[0]) is None   # earlier run: cannot step back to it


def test_album_order_and_up_next():
    h = History()
    h.add(entry("One", 1, 77))
    h.add(entry("Two", 2, 77))
    assert h.album_in_order()
    h.add(entry("Other", 5, 99))
    assert not h.album_in_order()
    tracks = [catalog.AlbumTrack(f"T{i}", "X", "Alb", i, 1, None, None) for i in range(1, 6)]
    nxt = album_up_next(tracks, "T2", 2, 1)
    assert [i.title for i in nxt] == ["T3", "T4", "T5"]
    assert album_up_next(tracks, "Missing", 0) == []


def test_queue_rows_from_apple_music():
    rows = [["Lavender Sunflower", "Tory Lanez — Alone at Prom"], ["Traphouse", "Tory Lanez & Nyce"], ["Say It", "Tory Lanez"]]
    items = queue_from_rows(rows, "Lavender Sunflower")
    assert [(i.title, i.artist) for i in items] == [("Traphouse", "Tory Lanez & Nyce"), ("Say It", "Tory Lanez")]
    # without the current song in the list, everything is up next
    assert len(queue_from_rows(rows[1:], "Lavender Sunflower")) == 2


def test_art_size():
    assert catalog.art_size("https://x/100x100bb.jpg", 120) == "https://x/120x120bb.jpg"
    assert catalog.art_size(None, 120) is None


def _window(queue_shown=True):
    w = MainWindow("albums", queue_shown)
    w.resize(1920, 1080)
    return w


def _paint(widget):
    img = QImage(widget.size(), QImage.Format_ARGB32_Premultiplied)
    img.fill(0)
    widget.render(img)
    return img


def test_queue_panel_clicks_and_tabs(qapp):
    w = _window()
    w.set_track("Now", "Artist", "Album")
    w.set_queue([QueueItem(f"Song {i}", "Artist", art_url=f"u{i}") for i in range(6)], "Up next on Apple Music",
                [QueueItem("Before", "Artist")])
    asked, played = [], []
    w.want_art.connect(asked.append)
    w.queue_play.connect(lambda m, i: played.append((m, i)))
    q = w.queue_panel
    _paint(q)
    assert "u0" in asked
    rows = dict(q._hits)
    assert q.hit(rows["row:1"].center()) == "row:1"
    q.clicked("row:1", None)
    assert played == [("next", 1)]
    q.clicked("tab:recent", None)
    assert q.rows()[0].title == "Before"
    q.clicked("row:0", None)
    assert played[-1] == ("recent", 0)


def test_up_next_rows_show_a_placeholder_until_the_cover_arrives(qapp):
    w = _window()
    w.set_queue([QueueItem("No Cover Yet", "Artist")], "Up next", [])
    q = w.queue_panel
    before = _paint(q)
    rows = dict(q._hits)
    thumb = rows["row:0"].adjusted(9, 0, 0, 0)
    cx, cy = int(thumb.x() + 20), int(thumb.center().y())
    note = before.pixelColor(int(cx - 3), int(cy + 4))           # the note's head
    corner = before.pixelColor(int(thumb.x() + 4), int(cy - 15))  # the placeholder around it
    assert note.lightness() > corner.lightness() + 20, "a placeholder with a music note shows until the cover arrives"
    assert before.pixelColor(cx, cy).red() < 200
    # the cover arrives: the same spot now shows it
    w.queue["next"][0][0].art_url = "https://x/120x120bb.jpg"
    cover = QImage(96, 96, QImage.Format_RGB32)
    cover.fill(QColor(250, 20, 20))
    w.set_thumb("https://x/120x120bb.jpg", cover)
    after = _paint(q)
    assert after.pixelColor(cx, cy).red() > 200 and after.pixelColor(cx, cy).green() < 80


class _Hit:
    def __init__(self, art):
        self.artwork_url = art


def test_cover_lookup_finds_each_song_once_and_remembers_it(tmp_path):
    asked = []

    def search(title, artist, album=""):
        asked.append(title)
        return _Hit("https://a/100x100bb.jpg") if title != "Unknown" else None
    path = tmp_path / "art_lookup.json"
    c = CoverLookup(path, search=search)
    assert c.claim("Ivy", "Frank Ocean")
    assert not c.claim("Ivy", "Frank Ocean"), "a song being looked up isn't looked up again"
    assert c.lookup("Ivy", "Frank Ocean", "Blonde") == "https://a/120x120bb.jpg"
    assert not c.claim("IVY", "Frank Ocean & Someone"), "same song, same key"
    assert c.claim("Unknown", "Nobody") and c.lookup("Unknown", "Nobody") is None
    assert not c.claim("Unknown", "Nobody"), "a song the catalog doesn't know isn't asked again this run"
    assert asked == ["Ivy", "Unknown"]
    # saved: a new run knows the cover without asking, but tries the missing song again
    again = CoverLookup(path, search=search)
    assert again.known("Ivy", "Frank Ocean") == "https://a/120x120bb.jpg"
    assert not again.needs_lookup("Ivy", "Frank Ocean") and again.needs_lookup("Unknown", "Nobody")
    assert json.loads(path.read_text()) == {song_key("Ivy", "Frank Ocean"): "https://a/120x120bb.jpg"}
    items = [QueueItem("Ivy", "Frank Ocean"), QueueItem("Other", "X")]
    assert again.fill(items) == 1 and items[0].art_url and not items[1].art_url


def test_a_song_search_miss_falls_back_to_the_artists_albums(tmp_path):
    fetched = []

    def albums_for(artist):
        fetched.append(artist)
        return [catalog.Album("Blonde", "2016", "https://a/blonde/400x400bb.jpg", None, 1),
                catalog.Album("channel ORANGE", "2012", "https://a/orange/400x400bb.jpg", None, 2)]
    c = CoverLookup(tmp_path / "a.json", search=lambda t, a, al="": None, albums_for=albums_for)
    assert c.claim("Nikes", "Frank Ocean") and c.lookup("Nikes", "Frank Ocean", "Blonde") == "https://a/blonde/120x120bb.jpg"
    assert c.claim("Lost", "Frank Ocean") and c.lookup("Lost", "Frank Ocean", "channel ORANGE") == \
        "https://a/orange/120x120bb.jpg"
    assert fetched == ["Frank Ocean"], "the artist's albums are fetched once"
    assert c.claim("Other", "Frank Ocean") and c.lookup("Other", "Frank Ocean", "Endless") is None


def test_a_failed_cover_lookup_can_be_tried_again(tmp_path):
    def broken(title, artist, album=""):
        raise OSError("no network")
    c = CoverLookup(tmp_path / "a.json", search=broken)
    assert c.claim("Song", "Artist") and c.lookup("Song", "Artist") is None
    assert c.needs_lookup("Song", "Artist"), "a network error isn't the same as not found"
