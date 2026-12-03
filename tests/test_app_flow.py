"""The whole app in an invisible Qt session, fed with fake Windows media info."""
import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

EM = "—"
APPLE_ID = "AppleInc.AppleMusicWin_nzyj5cx40ttqa!App"


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


class InlinePool:
    """Runs the app's background lookups right away, so tests don't depend on how fast a machine is."""

    def submit(self, fn, *args, **kwargs):
        from concurrent.futures import Future
        f = Future()
        try:
            f.set_result(fn(*args, **kwargs))
        except Exception as e:
            f.set_exception(e)
        return f

    def shutdown(self, wait=True, cancel_futures=False):
        pass


def _cleanup(g):
    g.render_timer.stop()
    g.house_timer.stop()
    g.tray_timer.stop()
    g._quitting = True          # closing the window here must not quit the test run
    g.window.close()
    if g.settings_win is not None:
        g.settings_win.close()
    for w in g.sticker_windows.values():
        w.close()
    g.tray.hide()


@pytest.fixture
def gb(qapp, monkeypatch):
    from glowbeat import app as app_mod
    from glowbeat.paths import settings_file
    if settings_file().exists():
        settings_file().unlink()
    from glowbeat.catalog import CatalogHit
    from glowbeat.lyrics import parse_lrc

    monkeypatch.setattr(app_mod.MediaWatcher, "start", lambda self: None)
    monkeypatch.setattr(app_mod.AudioEngine, "start", lambda self: None)
    monkeypatch.setattr(app_mod.AppleMusicUI, "start", lambda self: None)
    import sys
    if sys.platform == "darwin":   # the Mac's own watcher and listener don't run in tests either
        from glowbeat import mac_audio, mac_media
        monkeypatch.setattr(mac_media.MacMediaWatcher, "start", lambda self: None)
        monkeypatch.setattr(mac_audio.MacAudioEngine, "start", lambda self: None)
    monkeypatch.setattr(app_mod.system, "output_devices", lambda: ["Speakers [Loopback]"])
    calls = {"catalog": 0, "lyrics": 0}

    def fake_search(title, artist, album=""):
        calls["catalog"] += 1
        return CatalogHit(title=title, artist=artist, album=album or "Album", duration=200.0, artwork_url=None)

    def fake_fetch(self, title, artist, album="", duration=None):
        calls["lyrics"] += 1
        ly = parse_lrc("[00:10.00]first line\n[00:50.00]second line\n[01:30.00]third line")
        ly.source = "fake"
        return ly

    monkeypatch.setattr(app_mod.catalog, "search_song", fake_search)
    monkeypatch.setattr(app_mod.LyricsProvider, "fetch", fake_fetch)
    monkeypatch.setattr(app_mod.catalog, "artist_albums", lambda artist: [])
    from glowbeat import artlookup
    monkeypatch.setattr(artlookup, "artist_album_list", lambda artist: [])   # no network in tests
    g = app_mod.GlowbeatApp(qapp, demo=False)
    g.pool.shutdown(wait=False)
    g.pool = InlinePool()     # lookups finish before the next line, on any machine
    assert not g.window.picker.isHidden(), "a first start asks for the music app"
    g.choose_service("apple_music")
    g._calls = calls
    yield g
    _cleanup(g)


def pump(qapp, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        qapp.processEvents()
        time.sleep(0.005)


def pump_until(qapp, cond, timeout=8.0):
    """Runs the app until cond() holds, so a slow machine (GitHub's Intel Macs) only takes longer."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        qapp.processEvents()
        if cond():
            return True
        time.sleep(0.005)
    return cond()


def snap(title="Flowers", sub=f"Miley Cyrus {EM} Endless Summer Vacation", playing=True, art=None):
    from glowbeat.smtc import MediaSnapshot
    from glowbeat.text import split_apple_music_subtitle
    artist, album = split_apple_music_subtitle(sub)
    return MediaSnapshot(app_id=APPLE_ID, is_apple_music=True, title=title, artist=artist, album=album,
                         playing=playing, art=art, art_hash="h1" if art else "")


def reading(title="Flowers", value=50.0, maximum=200.0, paused=False, current=None):
    from glowbeat.am_ui import AMReading
    return AMReading(title=title, subtitle=f"Miley Cyrus {EM} Endless Summer Vacation", artist="Miley Cyrus",
                     album="Endless Summer Vacation", paused=paused, value=value, maximum=maximum,
                     current_s=current, at=time.monotonic())


def test_full_flow(gb, qapp):
    gb.on_snapshot(snap())
    assert gb.playing and gb.track.title == "Flowers" and gb.track.artist == "Miley Cyrus"
    # background lookups finish and report back
    assert pump_until(qapp, lambda: not gb.lyrics.empty and gb.track.duration == 200.0)
    assert gb._calls == {"catalog": 1, "lyrics": 1}

    # Apple Music's progress bar says 50 of 200 seconds (bar maximum equals song length)
    gb.on_am_reading(reading(value=50.0, maximum=200.0))
    assert 50.0 <= gb.clock.position() <= 51.0

    # frames draw the wallpaper, the light along the window's edges and the right lyric line
    assert pump_until(qapp, lambda: gb.fade > 0.5 and gb.window.light.showing() and gb.window.lyrics.idx == 1)
    assert gb.window.light.showing()
    assert gb.window.scene is not None
    assert gb.window.lyrics.idx == 1  # "second line" starts at 50 s


def test_lyric_line_follows_clock(gb, qapp):
    gb.on_snapshot(snap())
    pump(qapp, 0.3)
    gb.on_am_reading(reading(value=50.0, maximum=200.0))
    pump(qapp, 0.2)
    assert gb.window.lyrics.idx == 1
    gb.on_am_reading(reading(value=95.0, maximum=200.0))  # seek
    pump(qapp, 0.1)
    assert gb.window.lyrics.idx == 2


def test_fraction_progress_bar(gb, qapp):
    gb.on_snapshot(snap())
    pump(qapp, 0.3)
    gb.on_am_reading(reading(value=0.25, maximum=1.0))  # fraction style bar: 25 % of 200 s
    assert 49.5 <= gb.clock.position() <= 51.0


def test_pause_fades_out_and_stops_drawing(gb, qapp):
    gb.on_snapshot(snap())
    pump(qapp, 0.5)
    assert gb.render_timer.isActive()
    gb.on_snapshot(snap(playing=False))
    assert not gb.playing
    # the light fades out, then drawing stops (it takes longer on a slow machine, but it must happen)
    assert pump_until(qapp, lambda: gb.fade == 0.0 and not gb.render_timer.isActive(), timeout=12.0)
    assert not gb.window.light.showing()
    # resumes
    gb.on_snapshot(snap(playing=True))
    assert pump_until(qapp, lambda: gb.render_timer.isActive() and gb.fade > 0)


def test_window_reading_does_not_override_media_controls(gb, qapp):
    gb.on_snapshot(snap(title="Song A"))
    gb.on_am_reading(reading(title="Song B"))
    assert gb.track.title == "Song A"


def test_window_reading_used_when_media_controls_missing(gb, qapp):
    from glowbeat.smtc import MediaSnapshot
    gb.on_snapshot(MediaSnapshot())  # Apple Music not in Windows media controls
    gb.on_am_reading(reading(title="Only In Window", paused=False))
    assert gb.track.title == "Only In Window" and gb.playing
    gb.on_am_reading(reading(title="Only In Window", paused=True))
    assert not gb.playing


def test_track_change_ignores_late_results(gb, qapp):
    gb.on_snapshot(snap(title="First"))
    gb.on_snapshot(snap(title="Second"))
    pump(qapp, 0.4)
    assert gb.track.title == "Second" and not gb.lyrics.empty


def test_album_art_sets_colors_and_tray(gb, qapp):
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QColor, QImage
    img = QImage(64, 64, QImage.Format_RGB32)
    img.fill(QColor(20, 200, 90))
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    gb.on_snapshot(snap(art=bytes(ba.data())))
    assert gb.track.art_applied
    g = max(gb.palette, key=lambda c: c[1])
    assert g[1] > 0.7  # green dominates


def test_settings_changes_apply(gb, qapp):
    gb.on_snapshot(snap())
    pump(qapp, 0.2)
    for name, value in [("thickness", 140), ("placement", "bottom"), ("style", "neon"), ("style", "aurora"),
                        ("style", "halo"), ("use_album_colors", False), ("custom_color", "#ff0000"),
                        ("lyrics_size", 50), ("optimized", True), ("light_enabled", False),
                        ("light_enabled", True), ("main_screen", QApplication.primaryScreen().name()),
                        ("view", "lyrics"), ("queue_shown", False), ("queue_shown", True), ("view", "albums"),
                        ("wallpaper_enabled", False), ("wallpaper_enabled", True), ("wallpaper_style", "cover"),
                        ("wallpaper_motion", 20), ("tray_pulse", False), ("follow", "any"), ("follow", "apple_music")]:
        gb.change(name, value)
        pump(qapp, 0.05)
    assert gb.render_timer.interval() == 33
    assert gb.palette == [(1.0, 0.0, 0.0)]
    active = {st.name for st in gb.window.light.glow.strips if st.active}
    assert "top" not in active
    assert gb.window.lyrics.font_px > 50   # the lyrics size follows the setting
    gb.refresh_menu()
    gb.open_settings()
    w = gb.settings_win
    assert w.isVisible()
    for i in range(w.stack.count()):  # every page builds and paints
        w.stack.setCurrentIndex(i)
        pump(qapp, 0.05)
        w.grab()
    w.refresh_status()
    w.close()


def test_player_buttons_reach_the_music_app(gb, qapp):
    sent = []
    gb.media.send = sent.append
    gb.on_snapshot(snap())
    pump(qapp, 0.2)
    w = gb.window
    assert w.isVisible() and w.isFullScreen()
    p = w.now_playing
    p.grab()  # paints and records button areas
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent
    hits = dict(p._hits)
    for name in ("playpause", "next", "prev"):
        r = hits[name]
        ev = QMouseEvent(QEvent.MouseButtonPress, r.center(), r.center() + QPointF(p.pos()), Qt.LeftButton,
                         Qt.LeftButton, Qt.NoModifier)
        p.mousePressEvent(ev)
    assert sent == ["playpause", "next", "prev"]
    # the view switch and the queue button are remembered
    p.clicked("view:lyrics", None)
    assert w.view == "lyrics" and gb.s.view == "lyrics" and w.lyrics.isVisible() and not w.albums.isVisible()
    p.clicked("queue", None)
    assert not w.queue_shown and gb.s.queue_shown is False and not w.queue_panel.isVisible()
    from glowbeat.settings import Settings
    saved = Settings.load()
    assert (saved.view, saved.queue_shown) == ("lyrics", False)
    p.clicked("view:albums", None)
    p.clicked("queue", None)
    assert w.view == "albums" and w.queue_shown
    w.grab()


def test_stickers_add_and_remove(gb, qapp, tmp_path):
    from PySide6.QtGui import QColor, QImage, QPainter
    img = QImage(300, 300, QImage.Format_RGB32)
    img.fill(QColor(250, 250, 250))
    pt = QPainter(img)
    pt.setBrush(QColor(220, 40, 60))
    pt.setPen(Qt.NoPen)
    pt.drawEllipse(80, 80, 140, 140)
    pt.end()
    path = str(tmp_path / "photo.png")
    img.save(path)
    gb.add_sticker(path)
    assert len(gb.s.stickers) == 1 and len(gb.sticker_windows) == 1
    sid = gb.s.stickers[0]["id"]
    w = gb.sticker_windows[sid]
    # the white background is cut away: corners are see-through, the middle is not
    shot = w.grab().toImage()
    assert shot.pixelColor(2, 2).alpha() < 20
    assert shot.pixelColor(shot.width() // 2, shot.height() // 2).alpha() > 240
    gb.remove_sticker(sid)
    assert not gb.s.stickers and not gb.sticker_windows


def test_song_timing_nudge(gb, qapp):
    gb.on_snapshot(snap())
    gb.nudge_song(+250)
    gb.nudge_song(+250)
    assert gb.lyric_offset() == pytest.approx(0.5)
    gb.nudge_song(None)
    assert gb.lyric_offset() == pytest.approx(0.0)


def test_demo_mode_runs(qapp, monkeypatch):
    from glowbeat import app as app_mod
    g = app_mod.GlowbeatApp(qapp, demo=True)
    try:
        pump(qapp, 1.2)
        assert g.fade > 0.5 and g.window.light.showing()
        assert not g.window.lyrics.lyrics.empty
    finally:
        _cleanup(g)


def test_continue_playing_list(gb, qapp):
    sent = []
    gb.media.send = sent.append
    gb.history.entries.clear()
    gb.history.session.clear()
    gb.on_snapshot(snap())
    pump(qapp, 0.3)
    gb.on_snapshot(snap(title="Jaded"))
    pump(qapp, 0.3)
    p = gb.window
    recent = p.queue["recent"][0]
    assert recent and recent[0].title == "Flowers"
    gb.on_am_reading(reading(title="Jaded", value=10.0))
    gb.queue_play("recent", 0)
    assert sent[-1] == "back:2"          # restart Jaded, then back to Flowers
    # Apple Music's Playing Next list, once read, becomes the up next list
    gb.on_am_queue([["Jaded", "Miley Cyrus"], ["River", "Miley Cyrus"], ["Violet Chemistry", "Miley Cyrus"]], "Jaded")
    assert [i.title for i in p.queue["next"][0]] == ["River", "Violet Chemistry"]
    assert p.queue["next"][1] == "Up next on Apple Music"
    # a click presses that song in Apple Music's own list
    asked = []
    gb.am.request_play = lambda title, index, done: (asked.append((title, index)), done(True, "row (invoke)"))
    n = len(sent)
    gb.queue_play("next", 1)
    assert asked == [("Violet Chemistry", 1)] and len(sent) == n
    # when Apple Music's list can't be pressed, it steps through the queue instead
    gb.am.request_play = lambda title, index, done: done(False, "no Playing Next list")
    gb.queue_play("next", 1)
    assert sent[-1] == "skip:2"
    p.grab()


def test_not_playing_is_not_history(gb, qapp):
    gb.history.entries.clear()
    gb.history.session.clear()
    gb.on_snapshot(snap(title="Not Playing", sub=""))
    pump(qapp, 0.3)
    gb.on_snapshot(snap())
    pump(qapp, 0.3)
    assert all(e.title != "Not Playing" for e in gb.history.entries)


def test_wallpaper_holds_still_while_paused(gb, qapp):
    gb.s.wallpaper_enabled = True
    gb.on_snapshot(snap())
    pump(qapp, 0.3)
    assert gb.wallpaper_moving() and gb.window.scene is not None
    gb.on_snapshot(snap(playing=False))
    assert not gb.wallpaper_moving(), "a paused song holds the wallpaper still"
    pump(qapp, 0.3)
    frame = gb.window.scene
    pump(qapp, 0.3)
    assert gb.window.scene is frame and frame is not None, "it stays up, still, while paused"


def test_window_keys_and_closing(gb, qapp):
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtCore import QEvent
    w = gb.window
    assert w.isFullScreen()

    def key(k):
        w.keyPressEvent(QKeyEvent(QEvent.KeyPress, k, Qt.NoModifier))
        pump(qapp, 0.05)
    key(Qt.Key_Escape)
    assert not w.isFullScreen() and w.isVisible()
    key(Qt.Key_F11)
    assert w.isFullScreen()
    key(Qt.Key_F11)
    assert not w.isFullScreen()
    sent = []
    gb.media.send = sent.append
    key(Qt.Key_Space)
    assert sent == ["playpause"]
    # starting Glowbeat again brings the window back
    w.hide()
    gb.show_window()
    assert w.isVisible() and w.isFullScreen()
    # closing the window quits Glowbeat
    quits = []
    gb.quit = lambda: quits.append(1)
    w.close()
    assert quits == [1]


def test_up_next_covers_are_looked_up_once(gb, qapp, monkeypatch):
    from glowbeat.catalog import CatalogHit
    asked = []

    def search(title, artist, album=""):
        asked.append(title)
        return CatalogHit(title=title, artist=artist, album=album, duration=200.0,
                          artwork_url=f"https://a/{title}/600x600bb.jpg")
    gb.covers.search = search
    gb.history.entries.clear()
    gb.history.session.clear()
    gb.on_snapshot(snap(title="Jaded"))
    pump(qapp, 0.3)
    gb.on_am_queue([["Jaded", "Miley Cyrus"], ["River", f"Miley Cyrus {EM} Endless Summer Vacation"],
                    ["Violet Chemistry", "Miley Cyrus"]], "Jaded")
    pump(qapp, 0.6)
    items = gb.window.queue["next"][0]
    assert [i.art_url for i in items] == ["https://a/River/120x120bb.jpg", "https://a/Violet Chemistry/120x120bb.jpg"]
    # the same songs again: nothing new is looked up
    gb.am_queue_items = []
    gb.on_am_queue([["River", "Miley Cyrus"], ["Violet Chemistry", "Miley Cyrus"]], "Jaded")
    pump(qapp, 0.3)
    assert sorted(asked) == ["River", "Violet Chemistry"], "each song is looked up once"
    assert all(i.art_url for i in gb.window.queue["next"][0])


def test_skip_commands_step_through_the_queue(monkeypatch):
    from glowbeat import smtc

    class Op:
        def get(self):
            return True

    class Session:
        def __init__(self):
            self.calls = []

        def try_skip_next_async(self):
            self.calls.append("next")
            return Op()

        def try_skip_previous_async(self):
            self.calls.append("prev")
            return Op()

    monkeypatch.setattr(smtc.time, "sleep", lambda s: None)
    w = smtc.MediaWatcher(follow=lambda: "apple_music", on_snapshot=lambda s: None)
    s = Session()
    w.send("skip:3")
    w.send("back:2")
    w._run_commands(s)
    assert s.calls == ["next", "next", "next", "prev", "prev"]


def test_music_app_picker_and_services(gb, qapp):
    from glowbeat import services
    from glowbeat.settings import Settings
    w = gb.window
    assert w.picker.isHidden() and gb.s.service_chosen
    # picking another app on first start (or in Settings) is remembered and changes what Glowbeat says
    w.show_service_picker("apple_music")
    assert not w.picker.isHidden() and not w.albums.isVisible()
    w.picker.grab()
    hits = dict(w.picker._hits)
    assert set(hits) == {f"service:{k}" for k in services.KEYS}
    w.picker.clicked("service:spotify", None)
    assert w.picker.isHidden() and w.albums.isVisible()
    assert gb.s.follow == "spotify" and Settings.load().follow == "spotify"
    assert gb.play_prompt() == "Play a song in Spotify"
    assert w.now_playing.tips("app") == "Open Spotify"
    assert gb.target_exe() == "spotify.exe"
    # Spotify has no queue to read: refresh explains instead of poking Apple Music
    opened = []
    gb.am.request_open_queue = lambda done: opened.append(1)
    gb.refresh_queue()
    assert not opened and "Spotify" in w.empty_next
    gb.choose_service("apple_music")
    gb.refresh_queue()
    assert opened == [1] or not __import__("sys").platform == "win32"
