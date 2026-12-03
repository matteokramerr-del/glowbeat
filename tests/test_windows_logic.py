"""Media watcher and Apple Music window reader, run against fakes shaped like the Windows APIs."""
import datetime as dt
import threading
import time
import types

import fake_windows as fw
import pytest

EM = "—"
APPLE_ID = "AppleInc.AppleMusicWin_nzyj5cx40ttqa!App"
SPOTIFY_ID = "Spotify.exe"


@pytest.fixture(autouse=True)
def fake_winrt():
    fw.install()
    fw.FakeManager.sessions = []
    fw.FakeManager.current = None
    yield


def _collect(follow="apple_music", seconds=0.5):
    from glowbeat.smtc import MediaWatcher
    snaps = []
    w = MediaWatcher(follow=lambda: follow, on_snapshot=snaps.append)
    w.POLL = 0.05
    t = threading.Thread(target=w._run, daemon=True)
    t.start()
    time.sleep(seconds)
    w.stop()
    t.join(2)
    assert w.error == "", w.error
    return snaps


def test_apple_music_snapshot_split_and_art():
    art = b"\x89PNG fake image bytes"
    fw.FakeManager.sessions = [
        fw.FakeSession(SPOTIFY_ID, fw.FakeProps("Other", "Someone"), status=4),
        fw.FakeSession(APPLE_ID, fw.FakeProps("Anti-Hero", f"Taylor Swift {EM} Midnights", "", "", art), status=4),
    ]
    snaps = _collect("apple_music")
    s = snaps[-1]
    assert s.is_apple_music and s.title == "Anti-Hero"
    assert s.artist == "Taylor Swift" and s.album == "Midnights"
    assert s.playing is True
    assert s.art == art and s.art_hash
    assert s.duration is None and s.timeline_updated is None  # 1601 sentinel ignored


def test_follow_apple_only_ignores_spotify():
    fw.FakeManager.sessions = [fw.FakeSession(SPOTIFY_ID, fw.FakeProps("Song", "Band"), status=4)]
    snaps = _collect("apple_music", 0.3)
    assert snaps and not snaps[-1].has_track


def test_follow_any_prefers_playing_apple_then_current():
    paused_apple = fw.FakeSession(APPLE_ID, fw.FakeProps("A", f"X {EM} Y"), status=5)
    spotify = fw.FakeSession(SPOTIFY_ID, fw.FakeProps("Song", "Band", "LP"), status=4)
    fw.FakeManager.sessions = [paused_apple, spotify]
    fw.FakeManager.current = types.SimpleNamespace(source_app_user_model_id=APPLE_ID)
    s = _collect("any", 0.3)[-1]
    assert s.app_id == SPOTIFY_ID and s.artist == "Band" and s.album == "LP"
    paused_apple.status = 4
    s = _collect("any", 0.3)[-1]
    assert s.app_id == APPLE_ID


def test_valid_timeline_is_used():
    now = dt.datetime.now(dt.timezone.utc)
    fw.FakeManager.sessions = [fw.FakeSession(SPOTIFY_ID, fw.FakeProps("Song", "Band"), status=4,
                                              timeline=fw.FakeTimeline(position=33.0, end=200.0, updated=now))]
    s = _collect("any", 0.3)[-1]
    assert s.duration == pytest.approx(200.0)
    assert s.timeline_position == pytest.approx(33.0)
    assert s.timeline_updated == now


def test_manager_errors_are_survived():
    from glowbeat.smtc import MediaWatcher
    calls = {"n": 0}
    real = fw.FakeManager.request_async

    def flaky(cls=fw.FakeManager):
        calls["n"] += 1
        if calls["n"] == 1:
            return fw.Op(RuntimeError("not ready"))
        return real()
    fw.FakeManager.request_async = classmethod(lambda cls: flaky())
    try:
        snaps = []
        w = MediaWatcher(follow=lambda: "any", on_snapshot=snaps.append)
        w.POLL = 0.05
        t = threading.Thread(target=w._run, daemon=True)
        t.start()
        time.sleep(2.6)  # first attempt fails, waits 2 s, then recovers
        w.stop()
        t.join(2)
        assert calls["n"] >= 2 and snaps
    finally:
        fw.FakeManager.request_async = real


# ---------------------------------------------------------------- Apple Music window
def _reader(windows):
    from glowbeat import am_ui
    r = am_ui.AppleMusicUI()
    r.uia = fw.FakeUIA(windows)
    r.UIA = types.SimpleNamespace(IUIAutomationRangeValuePattern=object)
    return r


def test_reads_apple_music_window(monkeypatch):
    from glowbeat import am_ui
    monkeypatch.setattr(am_ui, "windows_of_process", lambda exe: [101])
    monkeypatch.setattr(am_ui, "window_title", lambda h: "Apple Music")
    r = _reader({101: fw.apple_music_window("Flowers", f"Miley Cyrus {EM} Endless Summer Vacation",
                                            play_label="Pause", value=61.0, maximum=200.0, swap=True)})
    reading = r.read_once()
    assert reading.title == "Flowers"
    assert reading.artist == "Miley Cyrus" and reading.album == "Endless Summer Vacation"
    assert reading.paused is False
    assert reading.value == 61.0 and reading.maximum == 200.0
    assert reading.current_s is None


def test_reads_time_labels_and_paused(monkeypatch):
    from glowbeat import am_ui
    monkeypatch.setattr(am_ui, "windows_of_process", lambda exe: [7])
    monkeypatch.setattr(am_ui, "window_title", lambda h: "Apple Music")
    r = _reader({7: fw.apple_music_window("Song", f"Band {EM} LP", play_label="Play", times=("1:05", "-2:10"))})
    reading = r.read_once()
    assert reading.paused is True and reading.current_s == 65 and reading.remaining_s == 130


def test_no_apple_music_window(monkeypatch):
    from glowbeat import am_ui
    monkeypatch.setattr(am_ui, "windows_of_process", lambda exe: [])
    assert _reader({}).read_once() is None
