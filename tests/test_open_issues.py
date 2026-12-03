"""Open issues 1 to 3 from CLAUDE.md."""
import logging
import sys

import pytest

from glowbeat import catalog

# restarting into an update.zip only happens on Windows; the Mac app is replaced from a new dmg
windows_only = pytest.mark.skipif(sys.platform != "win32", reason="update restarts are Windows only")


def _album(name, artist_id, year, cid, artist="Tyler, The Creator"):
    return {"wrapperType": "collection", "collectionName": name, "artistId": artist_id, "artistName": artist,
            "releaseDate": f"{year}-01-01T00:00:00Z", "collectionId": cid,
            "artworkUrl100": f"https://a/{cid}/100x100bb.jpg", "collectionViewUrl": f"https://m/{cid}"}


# ---------------------------------------------------------------- issue 1

def test_empty_song_search_says_what_apple_sent(caplog):
    def get_json(url, params):
        return {"results": [{"trackName": "I Am the Grinch", "artistName": "Tyler, The Creator"}]}
    with caplog.at_level(logging.INFO, logger="glowbeat.catalog"):
        hit = catalog.search_song("Foreword (feat. Rex Orange County)", "Tyler, The Creator", "Flower Boy",
                                  get_json=get_json)
    assert hit is None
    text = caplog.text
    assert "song search found no match" in text
    assert "'Tyler, The Creator Foreword' gave 1 songs (I Am the Grinch by Tyler, The Creator)" in text


def test_albums_found_by_name_carry_the_artist_number():
    def get_json(url, params):
        return {"results": [_album("Flower Boy", 420, 2017, 1), _album("IGOR", 420, 2019, 2),
                            _album("Other", 7, 2019, 3, artist="Tyler Childers")]}
    albums = catalog.artist_albums("Tyler, The Creator", get_json=get_json)
    assert [a.artist_id for a in albums] == [420, 420]
    assert catalog.artist_id_of(albums) == 420
    assert catalog.artist_id_of([]) == 0


def test_album_list_uses_the_artist_number_from_the_name_search(monkeypatch):
    from glowbeat import app as app_mod

    by_name = [catalog.Album("Flower Boy", "2017", None, None, 1, artist_id=420)]
    full = [catalog.Album(f"Album {i}", str(2024 - i), None, None, i + 10, artist_id=420) for i in range(20)]
    full.append(catalog.Album("Flower Boy", "2017", None, None, 1, artist_id=420))
    asked = []
    monkeypatch.setattr(app_mod.catalog, "artist_albums", lambda artist: list(by_name))
    monkeypatch.setattr(app_mod.catalog, "albums_by_artist_id", lambda aid: asked.append(aid) or list(full))

    sent = []

    class Bridge:
        class job:
            @staticmethod
            def emit(d):
                sent.append(d)

    fake = type("Fake", (), {"bridge": Bridge()})()
    monkeypatch.setattr(app_mod.catalog, "fetch_artwork", lambda url: None)
    app_mod.GlowbeatApp._albums_job(fake, 1, "Tyler, The Creator", "Flower Boy", 0, None)
    assert asked == [420]
    albums = sent[0]["albums"]
    assert len(albums) == 21 and sent[0]["current"] == 20


# ---------------------------------------------------------------- issue 2

@windows_only
def test_installed_app_restarts_through_explorer():
    from glowbeat.app import start_new_copy
    calls = []
    how = start_new_copy(r"C:\G\app", popen=lambda cmd, **kw: calls.append(cmd),
                         executable=r"C:\G\Glowbeat.exe")
    assert how == "explorer.exe"
    assert calls[0][0].lower().endswith("explorer.exe") and calls[0][1] == r"C:\G\Glowbeat.exe"


@windows_only
def test_a_blocked_start_is_reported_not_raised():
    from glowbeat.app import start_new_copy

    def blocked(cmd, **kw):
        raise OSError(4551, "An Application Control policy has blocked this file")
    assert start_new_copy(r"C:\G\app", popen=blocked, executable=r"C:\G\Glowbeat.exe") == ""
    tried = []

    def first_blocked(cmd, **kw):
        tried.append(cmd)
        if len(tried) == 1:
            raise OSError(4551, "blocked")
    assert start_new_copy(r"C:\src", popen=first_blocked, executable=r"C:\py\pythonw.exe") == "explorer.exe"
    assert tried[0] == [r"C:\py\pythonw.exe", r"C:\src\run_glowbeat.pyw"]


class _UpdateFake:
    UPDATE_HANDOVER_WAIT = 30.0

    def __init__(self):
        self.update_launched_at = 0.0
        self.update_gave_up = False
        self.quit_called = False

    def quit(self):
        self.quit_called = True


def _check(fake):
    from glowbeat.app import GlowbeatApp
    GlowbeatApp._check_for_update(fake)


@windows_only
def test_update_keeps_running_until_the_new_copy_says_hello(tmp_path, monkeypatch):
    from glowbeat import app as app_mod
    monkeypatch.setattr(app_mod, "data_dir", lambda: tmp_path)
    (tmp_path / "update.zip").write_bytes(b"zip")
    started = []
    monkeypatch.setattr(app_mod, "start_new_copy", lambda d: started.append(d) or "explorer.exe")
    fake = _UpdateFake()
    _check(fake)
    assert started and fake.update_launched_at and not fake.quit_called
    assert app_mod.GlowbeatApp.hand_over_for_update(fake)
    _check(fake)
    assert len(started) == 1, "one start per update, not one every few seconds"
    fake.update_launched_at -= 31
    _check(fake)
    assert fake.update_gave_up and not fake.quit_called
    _check(fake)
    assert len(started) == 1


@windows_only
def test_update_stays_when_the_start_fails(tmp_path, monkeypatch):
    from glowbeat import app as app_mod
    monkeypatch.setattr(app_mod, "data_dir", lambda: tmp_path)
    (tmp_path / "update.zip").write_bytes(b"zip")
    monkeypatch.setattr(app_mod, "start_new_copy", lambda d: "")
    fake = _UpdateFake()
    _check(fake)
    assert fake.update_gave_up and not fake.quit_called and not fake.update_launched_at


# ---------------------------------------------------------------- issue 3

PANEL = ("PlayQueueListView//ListView < //ScrollViewer < PaneRoot//SplitViewPane < NavView// < "
         "//InputSiteWindowClass < /Apple Music/WinUIDesktopWin32WindowClass")
LIBRARY = "//ListView < /Content/LandmarkTarget < NavView// < //InputSiteWindowClass < /Apple Music/"


def test_the_queue_panel_list_follows_its_tab():
    from glowbeat.am_ui import panel_list_kind
    assert panel_list_kind(PANEL, history_tab_on=False) == "next"
    assert panel_list_kind(PANEL, history_tab_on=True) == "history"
    assert panel_list_kind(LIBRARY, history_tab_on=False) == ""
    assert panel_list_kind(LIBRARY, history_tab_on=True) == ""


class _El:
    def __init__(self, name="", state=None):
        self.CurrentName, self.CurrentAutomationId, self.state = name, "", state


class _Win:
    def __init__(self, button):
        self.button = button

    def FindFirst(self, scope, cond):
        return self.button


def _fake_ui(queue_state, history_on=False):
    from glowbeat.am_ui import AppleMusicUI

    class Fake(AppleMusicUI):
        def __init__(self):
            super().__init__()
            self.queue_btn = _El("Queue", queue_state)
            self.next_tab = _El("Playing Next", 0 if history_on else 1)
            self.history_on = history_on
            self.pressed = []

        def _cond(self, prop, value):
            return (prop, value)

        def _main_windows(self):
            yield _Win(self.queue_btn)

        def _toggle_state(self, el):
            return el.state

        def _press(self, el):
            self.pressed.append(el.CurrentName)
            el.state = 1
            if el is self.next_tab:
                self.history_on = False
            return "toggle"

        def _history_tab_on(self, win):
            return self.history_on

        def _tab(self, win, name):
            return self.next_tab
    return Fake()


def test_an_open_queue_panel_is_not_pressed_closed(monkeypatch):
    import glowbeat.am_ui as am
    monkeypatch.setattr(am.time, "sleep", lambda s: None)
    ui = _fake_ui(queue_state=1)
    ok, how = ui._do_open()
    assert ok and ui.pressed == [] and "already open" in how


def test_a_closed_queue_panel_is_opened_once(monkeypatch):
    import glowbeat.am_ui as am
    monkeypatch.setattr(am.time, "sleep", lambda s: None)
    ui = _fake_ui(queue_state=0)
    ok, how = ui._do_open()
    assert ok and ui.pressed == ["Queue"]


def test_the_history_tab_is_switched_to_playing_next(monkeypatch):
    import glowbeat.am_ui as am
    monkeypatch.setattr(am.time, "sleep", lambda s: None)
    ui = _fake_ui(queue_state=1, history_on=True)
    ok, how = ui._do_open()
    assert ok and ui.pressed == ["Playing Next"] and "switched from History" in how


def test_a_row_press_apple_music_ignores_counts_as_not_done(monkeypatch):
    """Then the app steps through the queue with skip:N instead."""
    from glowbeat.am_ui import AMReading, AppleMusicUI
    import glowbeat.am_ui as am
    monkeypatch.setattr(am.time, "sleep", lambda s: None)
    clock = iter(range(0, 1000))
    monkeypatch.setattr(am.time, "monotonic", lambda: next(clock) * 0.3)

    class Items:
        def __init__(self, rows):
            self.rows = rows
            self.Length = len(rows)

        def GetElement(self, j):
            return self.rows[j]

    class Row:
        def __init__(self, title):
            self.title = title

        def FindAll(self, scope, cond):
            return Items([])

    rows = [Row("Friendly Hallucinations"), Row("Nikes")]

    class Lst:
        def FindAll(self, scope, cond):
            return Items(rows)

    class Fake(AppleMusicUI):
        playing = "Sober"

        def _cond(self, prop, value):
            return None

        def _item_cond(self):
            return None

        def _queue_lists(self):
            yield Lst(), PANEL, "next"

        def _texts(self, el, limit=4):
            return [el.title]

        def _press(self, el):
            return "default action"

        def read_once(self):
            return AMReading(title=self.playing)

    ui = Fake()
    ok, how = ui._do_play("Nikes", 1)
    assert not ok and "didn't play it" in how

    class Obeys(Fake):
        def _press(self, el):
            self.playing = el.title
            return "invoke"
    ok, how = Obeys()._do_play("Nikes", 1)
    assert ok and how == "row (invoke)"
