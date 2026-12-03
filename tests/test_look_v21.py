"""The look: light strip, Focus lyrics and the settings upgrades."""
import json

import numpy as np
from PySide6.QtGui import QImage

from glowbeat import lyrics_view as lv
from glowbeat import settings as st
from glowbeat.glow import FrameParams, ScreenGlow
from glowbeat.palette import build_lut


def test_light_strip_is_brightest_at_the_edge():
    g = ScreenGlow(800, 600, 130, "all")
    p = FrameParams(thickness=56, intensity=1.0, phase=0.1, wave_phase=0.2, energy=0.5, pulse=0.5, bass=0.5,
                    time=3.0, style="rim", base_thickness=56, color=1.0)
    img = g.compose_preview(p, build_lut([(1.0, 0.5, 0.2)]), background=(0, 0, 0), full=True).astype(float)
    assert np.isfinite(img).all()
    edge = img[300, 0:3].mean()
    inside = img[300, 90:100].mean()
    middle = img[300, 400]
    assert edge > 150 and edge > inside * 3 and middle.max() == 0


def test_word_starts_pace_words_inside_the_line():
    words = "I got that fire when I step in the room".split()
    t = lv.word_starts(words, 10.0, 13.5)
    assert len(t) == len(words) and t[0] == 10.0
    assert all(b > a for a, b in zip(t, t[1:]))
    assert t[-1] < 13.5
    # a long pause after the line does not stretch the words out
    slow = lv.word_starts(["Hello", "there"], 0.0, 30.0)
    assert slow[1] < 2.0
    assert lv.word_starts([], 0.0, 1.0) == []


def test_settings_upgrade_to_the_new_look(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"style": "aurora", "thickness": 95, "brightness": 58, "lyrics_position": "bottom"}))
    monkeypatch.setattr(st, "settings_file", lambda: path)
    s = st.Settings.load()
    assert (s.style, s.thickness, s.look_version) == ("rim", 56, 6)
    assert s.service_chosen and s.follow == "apple_music", "someone upgrading isn't asked for their music app"
    assert s.brightness >= 85
    # once upgraded, the person's own choices stay
    s.style = "neon"
    s.save()
    assert st.Settings.load().style == "neon"


def test_upgrade_to_focus_keeps_lyrics_readable(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"style": "rim", "lyrics_style": "stage", "lyrics_size": 80, "look_version": 3}))
    monkeypatch.setattr(st, "settings_file", lambda: path)
    s = st.Settings.load()
    assert (s.lyrics_size, s.look_version) == (52, 6)
    s.lyrics_size = 70
    s.save()
    assert st.Settings.load().lyrics_size == 70


def test_upgrade_to_the_window_keeps_the_queue_and_the_monitor(tmp_path, monkeypatch):
    """Desktop player settings carry over to the window, and the settings only it used are dropped."""
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"look_version": 4, "player_queue": False, "player_screen": "Sceptre L27",
                                "main_screen": "", "lyrics_card": True, "player_pos": {"x": [1, 2]},
                                "wallpaper_clock": True, "hide_in_fullscreen": True}))
    monkeypatch.setattr(st, "settings_file", lambda: path)
    s = st.Settings.load()
    assert (s.queue_shown, s.main_screen, s.view, s.look_version) == (False, "Sceptre L27", "albums", 6)
    s.save()
    saved = json.loads(path.read_text())
    for gone in ("player_queue", "player_screen", "lyrics_card", "player_pos", "wallpaper_clock", "hide_in_fullscreen",
                 "lyrics_enabled", "player_enabled", "light_screens"):
        assert gone not in saved, gone
    # a person's own monitor pick is never overwritten
    path.write_text(json.dumps({"look_version": 4, "player_screen": "B", "main_screen": "A"}))
    assert st.Settings.load().main_screen == "A"
    path.write_text(json.dumps({"view": "nonsense", "queue_shown": 1}))
    s = st.Settings.load()
    assert s.view == "albums" and s.queue_shown is True


def test_focus_lyrics_light_words_as_they_are_sung(qapp):
    from glowbeat.lyrics import Lyrics
    lyr = lv.LyricsView()
    lyr.resize(1400, 760)
    lyr.set_font_px(56)
    lyr.set_lyrics(Lyrics(times=[2.0, 6.0, 9.0], lines=["one two three four", "next line here", "last"]))
    lyr.opacity = 1.0
    lyr.idx, lyr.prev_idx, lyr.trans_start = 1, 0, 0.0
    img = QImage(lyr.size(), QImage.Format_ARGB32_Premultiplied)

    def bright(pos):
        lyr.pos = pos
        img.fill(0)
        lyr.render(img)
        a = np.frombuffer(img.constBits(), dtype=np.uint8).reshape(img.height(), img.bytesPerLine() // 4, 4)
        return int((a[..., 0] > 235).sum())
    early, late = bright(5.4), bright(7.6)
    assert late > early, "sung words get brighter"
    line = lyr._line(1)
    assert len(line.word_rects) == 3 and line.height > 0
    # the text column stays centered and readable in a wide window
    col = lyr.column()
    assert col.width() <= 56 * lyr.COLUMN and abs(col.center().x() - 700) < 1


def test_lyrics_view_says_when_there_are_none(qapp):
    lyr = lv.LyricsView()
    lyr.resize(800, 400)
    lyr.set_message("No synced lyrics for this song")
    img = QImage(lyr.size(), QImage.Format_ARGB32_Premultiplied)
    img.fill(0)
    lyr.render(img)
    a = np.frombuffer(img.constBits(), dtype=np.uint8).reshape(img.height(), img.bytesPerLine() // 4, 4)[..., 3]
    assert a.max() > 0, "the message is drawn"
