"""The music services, and the Mac's way of reading them (pure parts, so they run on any system)."""
import json

import numpy as np

from glowbeat import mac_audio, mac_media, services
from glowbeat.smtc import MediaWatcher


def test_every_service_has_a_way_in():
    assert services.KEYS[0] == "apple_music" and services.KEYS[-1] == "any"
    for s in services.SERVICES[:-1]:
        assert s.url.startswith("https://") and s.web_hosts, s.key
        assert s.win_ids or s.web_only, s.key
    assert services.get("nonsense").key == "apple_music"


def test_windows_sessions_match_their_service():
    sp, yt, tidal = services.get("spotify"), services.get("youtube_music"), services.get("tidal")
    assert sp.matches_app_id("Spotify.exe") and not sp.matches_app_id("AppleInc.AppleMusicWin_x!App")
    assert yt.matches_app_id("Chrome") and yt.matches_app_id("MSEdge"), "web players play in a browser"
    assert tidal.matches_app_id("com.squirrel.TIDAL.TIDAL")
    assert services.for_app_id("Chrome") is None and services.for_app_id("Spotify.exe").key == "spotify"
    from glowbeat.winutil import exe_for_app_id
    assert exe_for_app_id("com.squirrel.TIDAL.TIDAL") == "tidal.exe"


class _Session:
    def __init__(self, app_id, status=4):
        self.source_app_user_model_id = app_id
        self.status = status

    def get_playback_info(self):
        return type("I", (), {"playback_status": self.status})()


class _Mgr:
    def __init__(self, cur):
        self.cur = cur

    def get_current_session(self):
        return self.cur


def test_windows_follows_only_the_picked_service():
    apple = _Session("AppleInc.AppleMusicWin_nzyj5cx40ttqa!App", 5)
    spotify = _Session("Spotify.exe", 4)
    chrome = _Session("Chrome", 4)
    sessions = [apple, spotify, chrome]

    def pick(key):
        return MediaWatcher(follow=lambda: key)._choose(_Mgr(chrome), sessions)
    assert pick("apple_music") is apple
    assert pick("spotify") is spotify
    assert pick("youtube_music") is chrome
    assert pick("tidal") is chrome, "TIDAL's web player in a browser"
    assert pick("any") is chrome or pick("any") is spotify
    # TIDAL's own app wins over the browser once it plays
    tidal = _Session("com.squirrel.TIDAL.TIDAL", 4)
    assert MediaWatcher(follow=lambda: "tidal")._choose(_Mgr(chrome), [chrome, tidal]) is tidal


def test_mac_player_answers():
    music = mac_media.parse_player(mac_media.MUSIC, "playing\tIvy\tFrank Ocean\tBlonde\t249,04\t12.5\t4242")
    assert music == {"playing": True, "title": "Ivy", "artist": "Frank Ocean", "album": "Blonde",
                     "duration": 249.04, "position": 12.5, "extra": "4242"}
    sp = mac_media.parse_player(mac_media.SPOTIFY, "paused\tNikes\tFrank Ocean\tBlonde\t314000\t3.0\thttps://i/x.jpg")
    assert sp["duration"] == 314.0 and not sp["playing"] and sp["extra"] == "https://i/x.jpg"
    assert mac_media.parse_player(mac_media.MUSIC, "stopped") is None
    assert "next track" in mac_media.player_command(mac_media.SPOTIFY, "next")
    assert mac_media.player_command(mac_media.MUSIC, "bogus") == ""


def test_mac_browser_tabs():
    tab = lambda url, **d: url + "\n" + json.dumps(d) + mac_media.SEP  # noqa: E731
    out = (tab("https://music.youtube.com/watch?v=1", t="Old", a="X", paused=True, pos=3.0, dur=200.0)
           + tab("https://music.youtube.com/watch?v=2", t="Now", a="Y", al="Z", art="https://a/b.jpg", paused=False,
                 pos=61.2, dur=180.0)
           + tab("https://music.youtube.com/", t="", paused=True)
           + "garbage without a newline" + mac_media.SEP)
    tabs = mac_media.parse_browser(out)
    assert [t["title"] for t in tabs] == ["Now", "Old"], "playing tabs first, empty ones dropped"
    assert tabs[0]["position"] == 61.2 and tabs[0]["duration"] == 180.0 and tabs[0]["art"] == "https://a/b.jpg"
    # the scripts can sit inside AppleScript strings as they are
    for js in (mac_media.READ_JS, mac_media.control_js("next"), mac_media.control_js("prev"),
               mac_media.control_js("playpause")):
        assert '"' not in js and "\\" not in js
    s = mac_media.browser_script("com.google.Chrome", ["music.youtube.com"], mac_media.READ_JS)
    assert "execute t javascript" in s and 'u contains "music.youtube.com"' in s
    assert "do JavaScript" in mac_media.browser_script(mac_media.SAFARI, ["x"], "1")
    assert "open.spotify.com" in mac_media.web_hosts("any") and mac_media.web_hosts("spotify") == ["open.spotify.com"]


def test_mac_sound_blocks_become_mono():
    left, right = np.full(4, 0.5, np.float32), np.full(4, -0.1, np.float32)
    mono = mac_audio.planar_to_mono(np.concatenate([left, right]).tobytes(), 4, 2)
    assert mono.shape == (4,) and np.allclose(mono, 0.2)
    inter = np.array([0.5, -0.1] * 3, np.float32).tobytes()
    assert np.allclose(mac_audio.planar_to_mono(inter, 0, 2), 0.2)
