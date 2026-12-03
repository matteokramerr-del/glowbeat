"""2.4.1: the artist's real albums, Apple Music's real queue, and one panel over the wallpaper."""
from PySide6.QtCore import QRect, QRectF
from PySide6.QtGui import QColor, QImage

from glowbeat import catalog
from glowbeat.am_ui import list_kind
from glowbeat.main_window import QUEUE_W, MainWindow


def _album(name, artist_id, year, cid, kind="collection"):
    return {"wrapperType": kind, "collectionName": name, "artistId": artist_id, "artistName": "x",
            "releaseDate": f"{year}-01-01T00:00:00Z", "collectionId": cid,
            "artworkUrl100": f"https://a/{cid}/100x100bb.jpg", "collectionViewUrl": f"https://m/{cid}"}


def test_albums_by_artist_number_only_keep_that_artist():
    seen = {}

    def get_json(url, params):
        seen.update(params)
        return {"results": [
            {"wrapperType": "artist", "artistId": 420},
            _album("Flower Boy", 420, 2017, 1),
            _album("Flower Boy", 420, 2017, 2),            # the clean version
            _album("CHROMAKOPIA", 420, 2024, 3),
            _album("IGOR", 420, 2019, 4),
            _album("Summer Hits 2017", 999, 2017, 5),      # a compilation by someone else
        ]}
    albums = catalog.albums_by_artist_id(420, get_json=get_json)
    assert seen["id"] == 420 and seen["entity"] == "album"
    assert [a.title for a in albums] == ["CHROMAKOPIA", "IGOR", "Flower Boy"]
    assert catalog.current_album_index(albums, "Flower Boy") == 2


def test_album_search_by_name_needs_the_exact_artist():
    def get_json(url, params):
        assert params["term"] == "Tyler, The Creator"
        return {"results": [
            {**_album("Flower Boy", 1, 2017, 1), "artistName": "Tyler, The Creator"},
            {**_album("902180", 2, 2026, 2), "artistName": "Tyler Childers"},
        ]}
    albums = catalog.artist_albums("Tyler, The Creator", get_json=get_json)
    assert [a.title for a in albums] == ["Flower Boy"]


def test_song_search_keeps_a_comma_in_the_artist_name():
    terms = []

    def get_json(url, params):
        terms.append(params["term"])
        if params["term"].startswith("Tyler, The Creator"):
            return {"results": [{"trackName": "Foreword (feat. Rex Orange County)", "artistName": "Tyler, The Creator",
                                 "collectionName": "Flower Boy", "artistId": 420, "collectionId": 1}]}
        return {"results": []}
    hit = catalog.search_song("Foreword (feat. Rex Orange County)", "Tyler, The Creator", "Flower Boy", get_json=get_json)
    assert terms[0].startswith("Tyler, The Creator")
    assert hit is not None and hit.artist_id == 420


def test_only_the_playing_next_panel_counts_as_the_queue():
    assert list_kind("/Foreword/ < AlbumTracks/Flower Boy/ < /Apple Music/") == ""
    assert list_kind("QueueList// < PlayingNextView/Playing Next/") == "next"
    assert list_kind("/History/ < PlayingNextView/Playing Next/") == "history"


def test_layout_now_playing_centered_and_queue_on_the_left(qapp):
    w = MainWindow("albums", True)
    w.resize(1920, 1080)
    npr, q, area = w.np_rect(), w.queue_rect(), w.area_rect()
    assert abs(npr.center().x() - 960) <= 1 and npr.bottom() > 900
    assert q.x() < 40 and q.width() == QUEUE_W and not q.intersects(npr)
    assert area.x() > q.right() and area.bottom() < npr.y()
    w.set_queue_shown(False)
    assert not w.queue_panel.isVisible() and w.area_rect().x() < 40
    assert abs(w.np_rect().center().x() - 960) <= 1


def test_now_playing_controls_never_overlap(qapp):
    w = MainWindow("albums", True)
    for size, queue in (((1920, 1080), True), ((w.minimumWidth(), 680), True), ((w.minimumWidth(), 680), False)):
        w.set_queue_shown(queue)
        w.resize(*size)
        assert w.width() == size[0]
        w.now_playing.grab()
        hits = list(w.now_playing._hits)
        for i, (a, ra) in enumerate(hits):
            for b, rb in hits[i + 1:]:
                assert not ra.intersects(rb), f"{a} and {b} overlap at {size}"
        if queue:
            assert not w.queue_rect().intersects(w.np_rect()), size


def test_glass_shows_the_wallpaper_behind_it(qapp):
    w = MainWindow("albums", True)
    w.resize(1920, 1080)
    scene = QImage(192, 108, QImage.Format_RGB32)
    scene.fill(QColor(0, 200, 0))
    w.set_scene(scene)
    r = w.now_playing.content_rect()
    img = w.backdrop(w.now_playing, r)
    c = img.pixelColor(img.width() // 2, img.height() // 2)
    assert c.green() > 150 and c.red() < 60, "the glass takes the wallpaper's color"
