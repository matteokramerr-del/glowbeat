import pytest

from glowbeat import net
from glowbeat.am_ui import dedupe_marquee, parse_time
from glowbeat.clock import PlaybackClock
from glowbeat.lyrics import LyricsProvider, parse_lrc, pick_best
from glowbeat.text import primary_artist, similarity, simplify_title, split_apple_music_subtitle

EM = "—"


# ---------------------------------------------------------------- text
def test_apple_music_subtitle_split():
    assert split_apple_music_subtitle(f"Taylor Swift {EM} Midnights") == ("Taylor Swift", "Midnights")
    assert split_apple_music_subtitle(f"By Ludwig van Beethoven {EM} Berliner Philharmoniker {EM} Symphony No. 9") == (
        "Berliner Philharmoniker", "Symphony No. 9")
    # album names can contain the separator too
    assert split_apple_music_subtitle(f"Artist {EM} Album {EM} Deluxe") == ("Artist", f"Album {EM} Deluxe")
    # plain fields from other apps pass through
    assert split_apple_music_subtitle("Drake", "For All The Dogs") == ("Drake", "For All The Dogs")
    # invisible marks Apple Music sometimes adds
    assert split_apple_music_subtitle(f"‎SZA {EM} SOS‏") == ("SZA", "SOS")


def test_title_and_artist_cleanup():
    assert simplify_title("Blinding Lights (feat. Someone)") == "Blinding Lights"
    assert simplify_title("Here Comes the Sun - Remastered 2009") == "Here Comes the Sun"
    assert simplify_title("Song [Explicit]") == "Song"
    assert simplify_title("(Interlude)") == "(Interlude)"  # never empty
    assert primary_artist("Metro Boomin, The Weeknd & 21 Savage") == "Metro Boomin"
    assert primary_artist("Calvin Harris feat. Dua Lipa") == "Calvin Harris"
    assert primary_artist("Simon & Garfunkel".replace("&", "&")) == "Simon"  # split is expected here
    assert similarity("Beyoncé", "Beyonce") == 1.0
    assert similarity("Hello", "Goodbye") == 0.0


# ---------------------------------------------------------------- LRC
LRC = """[ar:Someone]
[ti:Test]
[00:01.50]First line
[00:04.00][00:20.00]Chorus line
[00:07.250]Third <00:07.50>word <00:08.00>stamps
[00:10.00]
[00:12.3]Short fraction
"""


def test_parse_lrc():
    ly = parse_lrc(LRC)
    assert ly.times == [1.5, 4.0, 7.25, 10.0, 12.3, 20.0]
    assert ly.lines[0] == "First line"
    assert ly.lines[1] == "Chorus line" and ly.lines[5] == "Chorus line"
    assert ly.lines[2] == "Third word stamps"
    assert ly.lines[3] == ""
    assert ly.index_at(0.5) == -1
    assert ly.index_at(1.5) == 0
    assert ly.index_at(6.9) == 1
    assert ly.index_at(500) == 5


def test_parse_lrc_offset():
    ly = parse_lrc("[offset:+500]\n[00:02.00]a\n[00:03.00]b")
    assert ly.times == [1.5, 2.5]
    ly = parse_lrc("[offset:-250]\n[00:02.00]a")
    assert ly.times == [2.25]


def test_parse_lrc_garbage():
    assert parse_lrc("").empty
    assert parse_lrc("no stamps here\nnone").empty
    assert parse_lrc(None).empty


def _item(i, track, artist, dur, synced=True, instrumental=False):
    return {"id": i, "trackName": track, "artistName": artist, "albumName": "x", "duration": dur,
            "instrumental": instrumental, "syncedLyrics": "[00:01.00]hi" if synced else None, "plainLyrics": "hi"}


def test_pick_best_prefers_matching_duration_and_synced():
    items = [
        _item(1, "Hello", "Adele", 366, synced=False),
        _item(2, "Hello", "Adele", 295),
        _item(3, "Hello (Live)", "Adele", 330),
        _item(4, "Hello", "Lionel Richie", 248),
    ]
    assert pick_best(items, "Hello", "Adele", 295)["id"] == 2
    # 20 s off is a different recording, reject
    assert pick_best([_item(5, "Hello", "Adele", 320)], "Hello", "Adele", 295) is None
    # wrong artist rejected
    assert pick_best([_item(4, "Hello", "Lionel Richie", 295)], "Hello", "Adele", 295) is None
    assert pick_best([], "a", "b", None) is None


class FakeLrclib:
    def __init__(self, get_result=None, search_results=None, fail=False):
        self.calls = []
        self.get_result = get_result
        self.search_results = search_results or {}
        self.fail = fail

    def __call__(self, url, params=None, timeout=8.0):
        self.calls.append((url, dict(params or {})))
        if self.fail:
            raise OSError("offline")
        if url.endswith("/get"):
            if self.get_result is None:
                raise net.HttpError(404, url)
            return self.get_result
        key = params.get("q") or params.get("track_name")
        return self.search_results.get(key, [])


def test_provider_get_then_search_and_cache():
    fake = FakeLrclib(get_result=None, search_results={"Hello": [_item(2, "Hello", "Adele", 295)]})
    p = LyricsProvider(get_json=fake)
    ly = p.fetch("Hello", "Adele", "25", 295.4)
    assert not ly.empty and ly.source == "lrclib:2" and ly.duration == 295
    n = len(fake.calls)
    assert fake.calls[0][0].endswith("/get") and fake.calls[0][1]["duration"] == 295
    # cached: no more calls
    ly2 = p.fetch("Hello", "Adele", "25", 295.4)
    assert len(fake.calls) == n and ly2.times == ly.times


def test_provider_not_found_is_cached_but_errors_are_not():
    fake = FakeLrclib(search_results={})
    p = LyricsProvider(get_json=fake)
    assert p.fetch("Nope Song", "Nobody").empty
    n = len(fake.calls)
    assert p.fetch("Nope Song", "Nobody").empty
    assert len(fake.calls) == n  # cached "none"

    offline = FakeLrclib(fail=True)
    p2 = LyricsProvider(get_json=offline)
    assert p2.fetch("Other Song", "Someone").empty
    n2 = len(offline.calls)
    p2.fetch("Other Song", "Someone")
    assert len(offline.calls) > n2  # tried again


def test_provider_falls_back_to_simplified_title():
    fake = FakeLrclib(search_results={"Song": [_item(9, "Song", "Main Artist", 200)]})
    p = LyricsProvider(get_json=fake)
    ly = p.fetch("Song (feat. Guest)", "Main Artist, Guest", "", 200)
    assert ly.source == "lrclib:9"


# ---------------------------------------------------------------- Apple Music window helpers
def test_parse_time_and_marquee():
    assert parse_time("1:05") == 65
    assert parse_time("-3:59") == 239
    assert parse_time("12:00") == 720
    assert parse_time("Paused") is None
    assert parse_time("") is None
    assert dedupe_marquee("Song TitleSong Title") == "Song Title"
    assert dedupe_marquee("abcabcabcabc") == "abc"
    assert dedupe_marquee("Plain") == "Plain"
    assert dedupe_marquee("") == ""


# ---------------------------------------------------------------- clock
class FakeTime:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def test_clock_runs_and_pauses():
    ft = FakeTime()
    c = PlaybackClock(now=ft)
    c.new_track("a", playing=True)
    ft.t += 10
    assert c.position() == pytest.approx(10)
    c.set_playing(False)
    ft.t += 5
    assert c.position() == pytest.approx(10)
    c.set_playing(True)
    ft.t += 2
    assert c.position() == pytest.approx(12)


def test_clock_converges_from_whole_second_readings():
    """True position is 30.73 s when we start reading a seconds counter 4x per second."""
    ft = FakeTime()
    c = PlaybackClock(now=ft)
    c.new_track("a", playing=True)
    true0 = 30.73
    start = ft.t
    for i in range(40):  # 10 seconds of readings
        ft.t = start + i * 0.25
        true_pos = true0 + (ft.t - start)
        c.observe_whole_seconds(float(int(true_pos)))
    ft.t = start + 10.0
    err = c.position() - (true0 + 10.0)
    assert abs(err) < 0.27, err


def test_clock_detects_seek():
    ft = FakeTime()
    c = PlaybackClock(now=ft)
    c.new_track("a", playing=True)
    c.observe_whole_seconds(20)
    ft.t += 1
    c.observe_whole_seconds(95)  # user jumped ahead
    assert 95 <= c.position() <= 96


def test_clock_fraction_and_exact():
    ft = FakeTime()
    c = PlaybackClock(now=ft)
    c.new_track("a", playing=True)
    c.observe_fraction(50.0, 1.0)
    assert c.position() == pytest.approx(50.0)
    ft.t += 1
    c.observe_fraction(51.4, 1.0)  # within resolution: no jump
    assert c.position() == pytest.approx(51.0)
    c.observe_exact(80.0)
    assert c.position() == pytest.approx(80.0)


@pytest.mark.parametrize("start_err", [-0.7, 0.0, 0.6])
@pytest.mark.parametrize("ui_lag", [0.0, 0.12])
def test_clock_stays_on_time_with_a_lagging_counter(start_err, ui_lag):
    """Apple Music shows floor(position) a little late; readings come every ~0.3 s with jitter.
    The clock must end up within about a tenth of a second, and never stay late."""
    import random
    rnd = random.Random(7)
    ft = FakeTime()
    c = PlaybackClock(now=ft)
    c.new_track("a", playing=True)
    start = ft.t
    true0 = 41.37
    c._set(true0 + start_err, start)
    c.known = True
    t = start
    errs = []
    while t < start + 20:
        t += 0.26 + rnd.random() * 0.12
        ft.t = t
        true_pos = true0 + (t - start)
        c.observe_whole_seconds(float(int(true_pos - ui_lag)))
        if t > start + 8:
            errs.append(c.position() - true_pos)
    late = -min(errs)
    early = max(errs)
    assert late < 0.2, late
    assert early < 0.25, early
