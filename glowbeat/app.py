"""Glowbeat app: wires music info, sound and the Glowbeat window (wallpaper, edge light, albums, lyrics,
Now Playing and the queue) together, plus stickers and the tray."""
from __future__ import annotations

import datetime as _dt
import math
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QObject, QPoint, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QActionGroup, QColor, QDesktopServices, QGuiApplication, QImage
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu, QSystemTrayIcon

from . import APP_NAME, APP_VERSION, catalog, log, monitors, services, system, winutil
from .am_ui import AMReading, AppleMusicUI
from .analysis import BeatAnalyzer
from .artlookup import CoverLookup
from .audio_capture import AudioEngine
from .clock import PlaybackClock
from .glow import FrameParams
from .lyrics import Lyrics, LyricsProvider
from .main_window import MainWindow, app_icon
from .palette import DEFAULT_PALETTE, accent_color, build_lut, extract_palette, hex_to_rgb
from .paths import data_dir
from .upnext import History, HistoryEntry, album_up_next, queue_from_rows
from .settings import PLACEMENT_LABELS, PLACEMENTS, STYLE_LABELS, STYLES, Settings
from .smtc import MediaSnapshot, MediaWatcher
from .stickers import StickerWindow, load_sticker, new_sticker
from .text import norm, primary_artist
from .tray import ring_icon
from .ui_kit import stylesheet
from .wallpaper import Wallpaper

_log = log.get("app")


@dataclass
class Track:
    title: str = ""
    artist: str = ""
    album: str = ""
    duration: float | None = None
    app_id: str = ""
    is_apple: bool = False
    started: float = 0.0
    seq: int = 0
    catalog_hit: object = None
    art_applied: bool = False
    art_requested: bool = False
    lyrics_requested: bool = False
    lyrics_done: bool = False
    logged_ui: bool = False


def image_to_rgb_array(img: QImage, size: int = 64) -> np.ndarray | None:
    if img is None or img.isNull():
        return None
    small = img.scaled(size, size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).convertToFormat(QImage.Format_RGB888)
    w, h, bpl = small.width(), small.height(), small.bytesPerLine()
    buf = np.frombuffer(small.constBits(), dtype=np.uint8, count=bpl * h).reshape(h, bpl)
    return buf[:, : w * 3].reshape(h, w, 3).copy()


class Bridge(QObject):
    snapshot = Signal(object)
    am_reading = Signal(object)
    am_queue = Signal(object, object)
    am_done = Signal(str, bool, str, object)   # what was asked, whether it worked, how, extra
    job = Signal(object)


class GlowbeatApp(QObject):
    def __init__(self, qapp: QApplication, demo: bool = False):
        super().__init__()
        self.qapp = qapp
        self.demo = demo
        self.s = Settings.load()
        self.bridge = Bridge()
        self.bridge.snapshot.connect(self.on_snapshot)
        self.bridge.am_reading.connect(self.on_am_reading)
        self.bridge.job.connect(self.on_job)
        self.bridge.am_queue.connect(self.on_am_queue)
        self.bridge.am_done.connect(self.on_am_done)

        self.analyzer = BeatAnalyzer()
        self.audio = system.audio_engine(self.analyzer, device_name=lambda: self.s.audio_device,
                                         target_exe=self.target_exe, music_playing=lambda: self.playing,
                                         service=lambda: self.s.follow,
                                         source_bundle=lambda: getattr(self.media, "current_bundle", ""))
        self.media = system.media_watcher(follow=lambda: self.s.follow, on_snapshot=self.bridge.snapshot.emit)
        # Apple Music for Windows' own window: exact progress and its Playing Next list
        self.am = AppleMusicUI(on_reading=self.bridge.am_reading.emit,
                               enabled=lambda: self.s.follow == "apple_music" or self.track.is_apple,
                               on_queue=self.bridge.am_queue.emit,
                               want_queue=lambda: bool(self.s.queue_shown))
        self.history = History(data_dir() / "history.json")
        self.covers = CoverLookup(data_dir() / "art_lookup.json")   # covers for Up Next songs
        self._paused_at = time.monotonic()
        self.am_queue_items: list = []     # Apple Music's own Playing Next, when it can be read
        self.album_next: list = []         # the rest of the album, when the album plays in order
        self.album_next_name = ""
        self.lyrics_provider = LyricsProvider()
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="work")
        self.clock = PlaybackClock()

        self.track = Track()
        self.track_key = None
        self.seq = 0
        self.playing = False
        self.snap_last: MediaSnapshot | None = None
        self.snap_time = 0.0
        self.am_last: AMReading | None = None
        self.am_time = 0.0
        self.last_tl_update = None
        self.art_hash_used = ""
        self.cover: QImage | None = None
        self.lyrics = Lyrics()

        self.palette = list(DEFAULT_PALETTE)
        self.lut_from = build_lut(self.palette)
        self.lut_to = self.lut_from
        self.lut_mix = 1.0
        self.accent = accent_color(self.palette)
        self.palette_color = 1.0

        self.fade = 0.0
        self.energy = 0.0
        self.bass = 0.0
        self.pulse = 0.0
        self.phase = 0.0
        self.wave_phase = 0.0
        self.last_beat_count = 0
        self.last_frame = time.monotonic()
        self.on_batt = False
        self._house_n = 0
        self._tray_glow = -1.0
        self._last_audio_log = 0.0
        self._started = time.monotonic()

        self.wallpaper = Wallpaper()
        self.window = MainWindow(self.s.view, self.s.queue_shown, app_icon())
        w = self.window
        w.command.connect(self.player_command)
        w.queue_play.connect(self.queue_play)
        w.queue_refresh.connect(self.refresh_queue)
        w.want_art.connect(self.fetch_thumb)
        w.view_changed.connect(lambda v: self.change("view", v))
        w.queue_shown_changed.connect(lambda v: self.change("queue_shown", v))
        w.wake_requested.connect(self.wake)
        w.resized.connect(self.on_window_resized)
        w.closed.connect(self.on_window_closed)
        w.service_chosen.connect(self.choose_service)
        w.service_name = services.get(self.s.follow).name
        self.sticker_windows: dict[str, StickerWindow] = {}
        self.settings_win = None
        self._identify = []
        self._quitting = False

        self.qapp.setStyleSheet(stylesheet(QColor.fromRgbF(*self.accent)))
        self.log_screens()
        self.configure_light()
        self.size_lyrics()
        self.update_queue()
        self.update_lyrics_message()
        self.load_stickers()
        gapp = QGuiApplication.instance()
        gapp.screenAdded.connect(lambda _s: QTimer.singleShot(600, self.on_screens_changed))
        gapp.screenRemoved.connect(lambda _s: QTimer.singleShot(600, self.on_screens_changed))
        for sc in QGuiApplication.screens():
            sc.geometryChanged.connect(lambda _g: QTimer.singleShot(400, self.on_screens_changed))

        self.tray = QSystemTrayIcon(ring_icon(None, self.accent))
        self.tray.setToolTip(APP_NAME)
        self.menu = QMenu()
        self.menu.aboutToShow.connect(self.refresh_menu)
        self.build_menu()
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.on_tray_activated)
        self.tray.show()

        self.render_timer = QTimer(self)
        self.render_timer.setTimerType(Qt.PreciseTimer)
        self.render_timer.timeout.connect(self.frame)
        # an update restart: the new copy is started first and this one quits once it says hello
        self.update_launched_at = 0.0      # when the new copy was started, 0 when none is on its way
        self.update_gave_up = False        # starting it failed, so wait for the next start of Glowbeat
        self.house_timer = QTimer(self)
        self.house_timer.timeout.connect(self.housekeeping)
        self.house_timer.start(500)
        self.tray_timer = QTimer(self)
        self.tray_timer.timeout.connect(self.pulse_tray)
        self.tray_timer.start(125)

        self.apply_palette_settings()
        if self.s.start_with_windows:
            system.set_start_at_login(True)
        if demo:
            self._demo_init()
        else:
            self.audio.start()
            self.media.start()
            self.am.start()
        self.show_window()
        if not self.s.service_chosen and not demo:
            self.window.show_service_picker(self.s.follow)   # a new person picks their music app first
        self.wake()
        _log.info("%s %s started (demo=%s, python %s, %s, following %s)", APP_NAME, APP_VERSION, demo,
                  sys.version.split()[0], sys.platform, self.service().name)

    # ------------------------------------------------------------------ monitors
    def log_screens(self) -> None:
        for sc in QGuiApplication.screens():
            g = sc.geometry()
            _log.info("monitor %s: %s %s at %d,%d size %dx%d scale %.2f%s", monitors.number(sc), sc.name(),
                      sc.model() or sc.manufacturer(), g.x(), g.y(), g.width(), g.height(), sc.devicePixelRatio(),
                      " (Windows main)" if sc is QGuiApplication.primaryScreen() else "")

    def on_screens_changed(self) -> None:
        self.log_screens()
        for sc in QGuiApplication.screens():
            try:
                sc.geometryChanged.disconnect()
            except (RuntimeError, TypeError):
                pass
            sc.geometryChanged.connect(lambda _g: QTimer.singleShot(400, self.on_screens_changed))
        if self.window.isFullScreen():
            self.place_window(full_screen=True)
        self.wake()

    def identify_monitors(self) -> None:
        from .monitors import IdentifyOverlay
        self._identify = [IdentifyOverlay(sc, QColor.fromRgbF(*self.accent)) for sc in QGuiApplication.screens()]
        for w in self._identify:
            w.show()

    # ------------------------------------------------------------------ the window
    def place_window(self, full_screen: bool = True) -> None:
        """Puts the window on the main monitor: full screen, or a large window in its middle."""
        w = self.window
        sc = monitors.main_screen(self.s)
        if sc is None:
            return
        avail = sc.availableGeometry()
        if w.isFullScreen():
            w.showNormal()
        if w.windowHandle() is not None:
            w.windowHandle().setScreen(sc)
        # the size it returns to when you leave full screen
        nw, nh = int(avail.width() * 0.8), int(avail.height() * 0.84)
        w.setGeometry(avail.x() + (avail.width() - nw) // 2, avail.y() + (avail.height() - nh) // 2, nw, nh)
        if full_screen:
            w.showFullScreen()
        else:
            w.show()

    def show_window(self) -> None:
        """Opens the window full screen on the main monitor, or brings it forward if it is open."""
        w = self.window
        if not w.isVisible():
            self.place_window(full_screen=True)
            _log.info("window open on %s (%dx%d, full screen %s)", monitors.main_screen(self.s).name(),
                      w.width(), w.height(), w.isFullScreen())
        if w.isMinimized():
            w.showFullScreen() if w.windowState() & Qt.WindowFullScreen else w.showNormal()
        w.raise_()
        w.activateWindow()
        self.wake()

    def on_window_closed(self) -> None:
        """Closing the window quits Glowbeat, like any app."""
        if not self._quitting:
            self.quit()

    def configure_light(self) -> None:
        self.window.light.configure(int(self.s.thickness * 1.9 + 24), self.s.placement)

    def size_lyrics(self) -> None:
        """The lyrics grow with the window: the size setting is for a 1080 pixel tall screen."""
        self.window.lyrics.set_font_px(self.s.lyrics_size * max(0.6, self.window.height() / 1080.0) * 1.45)

    def service(self) -> services.Service:
        return services.get(self.s.follow)

    def play_prompt(self) -> str:
        hint = getattr(self.media, "hint", "")    # the Mac says what permission is missing, if one is
        if hint:
            return hint
        svc = self.service()
        return "Play a song in your music app" if svc.key == "any" else f"Play a song in {svc.name}"

    def apple_window_queue(self) -> bool:
        """Apple Music for Windows' own Playing Next list can be read (only there, through its window)."""
        return system.IS_WINDOWS and self.s.follow == "apple_music"

    def update_lyrics_message(self) -> None:
        if not self.track_key or norm(self.track.title) == "not playing":
            msg = self.play_prompt()
        elif not self.lyrics.empty:
            msg = ""
        elif self.track.lyrics_requested and not getattr(self.track, "lyrics_done", False):
            msg = "Looking for lyrics..."
        else:
            msg = "No synced lyrics for this song"
        self.window.lyrics.set_message(msg)

    # -- Continue Playing ---------------------------------------------------
    def _remember_track(self, hit) -> None:
        t = self.track
        if not t.title or not t.artist or norm(t.title) == "not playing":
            return   # Apple Music's idle placeholder isn't a song
        self.history.add(HistoryEntry(
            title=t.title, artist=t.artist, album=(hit.album if hit else "") or t.album,
            art_url=catalog.art_size(hit.artwork_url, 120) if hit else None, url=hit.url if hit else None,
            collection_id=hit.collection_id if hit else 0, track_number=hit.track_number if hit else 0,
            disc_number=hit.disc_number if hit else 1))
        if hit is not None and hit.collection_id and self.history.album_in_order() and not self.demo:
            self.pool.submit(self._album_tracks_job, t.seq, hit.collection_id)
        self.update_queue()

    def _album_tracks_job(self, seq, collection_id) -> None:
        try:
            tracks = catalog.album_tracks(collection_id)
        except Exception as e:
            _log.info("album tracks failed: %s", e)
            return
        self.bridge.job.emit({"kind": "album_tracks", "seq": seq, "tracks": tracks})

    def on_am_queue(self, rows, title) -> None:
        items = queue_from_rows(rows, title or self.track.title) if rows else []
        if [(i.title, i.artist) for i in items] != [(i.title, i.artist) for i in self.am_queue_items]:
            self.am_queue_items = items
            if items:
                _log.info("Apple Music Playing Next: %d songs", len(items))
            self.update_queue()

    COVER_LOOKUPS_AT_ONCE = 2
    COVER_LOOKUP_ROWS = 60        # Up Next first, then History, only the songs near the top of each

    def update_queue(self) -> None:
        if self.am_queue_items:
            nxt, label = self.am_queue_items, "Up next on Apple Music"
        elif self.album_next:
            nxt, label = self.album_next, f"Next on {self.album_next_name}" if self.album_next_name else "Up next"
        else:
            nxt, label = [], "Up next"
        recent = [e.item() for e in self.history.recent(30)]
        self.covers.fill(nxt)
        self.covers.fill(recent)     # History songs the catalog missed at the time get a cover too
        self.window.set_queue(nxt, label, recent)
        self.look_up_covers(nxt + recent)

    def look_up_covers(self, items) -> None:
        """Apple Music's list is text only: find each song's cover in Apple's catalog, once per song."""
        if self.demo:
            return
        busy = len(self.covers.pending)
        for it in items[:self.COVER_LOOKUP_ROWS]:
            if busy >= self.COVER_LOOKUPS_AT_ONCE:
                break
            if it.art_url or not it.title or not self.covers.claim(it.title, it.artist):
                continue
            busy += 1
            self.pool.submit(self._cover_job, it.title, it.artist, it.album)

    def _cover_job(self, title, artist, album) -> None:
        url = self.covers.lookup(title, artist, album)
        self.bridge.job.emit({"kind": "cover_found", "title": title, "artist": artist, "url": url})

    def refresh_queue(self) -> None:
        """Read Apple Music's Playing Next again. If it isn't open, open it so it can be read.
        Other services have no list Glowbeat can read: Up Next comes from the album playing in order."""
        if not self.apple_window_queue():
            self.window.empty_next = (f"{self.service().name} doesn't share its queue, so Up Next shows the rest "
                                      "of the album when you play one in order.")
            self.update_queue()
            return
        if not self.am_queue_items and not self.demo:
            self.window.empty_next = "Looking for Playing Next in Apple Music..."
            self.window.queue_panel.update()
            self.am.request_open_queue(lambda ok, how: self.bridge.am_done.emit("open", ok, how, None))
        self.am.queue_poke.set()
        self.update_queue()

    def on_am_done(self, what: str, ok: bool, how: str, extra) -> None:
        _log.info("Apple Music %s: %s (%s)", what, "done" if ok else "not done", how)
        if what == "open" and not self.am_queue_items:
            self.window.empty_next = ("" if ok else
                                      "Open Playing Next in Apple Music (the list button at the top right), "
                                      "then click refresh.")
            self.window.queue_panel.update()
            QTimer.singleShot(1500, self.am.queue_poke.set)
        elif what == "play" and not ok and extra:
            # Apple Music's list couldn't be pressed, so step through the queue instead
            _log.info("Continue Playing: skip %d ahead", extra)
            self.media.send(f"skip:{extra}")

    def fetch_thumb(self, url: str) -> None:
        if self.demo or not url:
            return
        self.pool.submit(lambda: self.bridge.job.emit({"kind": "thumb", "url": url, "data": catalog.fetch_artwork(url)}))

    def queue_play(self, mode: str, index: int) -> None:
        """Play a song from the queue by stepping the music app through its queue."""
        if mode == "next":
            if self.am_queue_items and 0 <= index < len(self.am_queue_items):
                # press the song in Apple Music's own Playing Next list, which plays exactly that song
                item = self.am_queue_items[index]
                self.am.request_play(item.title, index,
                                     lambda ok, how: self.bridge.am_done.emit("play", ok, how, index + 1))
                return
            _log.info("Continue Playing: skip %d ahead", index + 1)
            self.media.send(f"skip:{index + 1}")
            return
        recent = self.history.recent(30)
        if not (0 <= index < len(recent)):
            return
        e = recent[index]
        steps = self.history.steps_back(e)
        if steps:
            presses = steps + (1 if self.clock.position() > 3.0 else 0)  # the first press restarts the song
            _log.info("Continue Playing: back %d", presses)
            self.media.send(f"back:{presses}")
        elif e.url:
            QDesktopServices.openUrl(QUrl(e.url))

    def player_command(self, cmd: str) -> None:
        if cmd == "open_app":
            system.open_service(self.s.follow if self.s.follow != "any" else
                                (services.for_app_id(self.track.app_id) or self.service()).key)
            return
        if self.demo:
            if cmd == "playpause":
                self.set_playing(not self.playing)
            return
        self.media.send(cmd)

    # ------------------------------------------------------------------ stickers
    def load_stickers(self) -> None:
        for st in list(self.s.stickers):
            self._show_sticker(st)

    def _show_sticker(self, st: dict) -> None:
        try:
            img = load_sticker(st["src"], bool(st.get("cutout", True)))
        except Exception as e:
            _log.warning("sticker %s could not load: %s", st.get("src"), e)
            return
        w = StickerWindow(st, img)
        w.changed.connect(self.sticker_changed)
        w.removed.connect(self.remove_sticker)
        x, y = int(st.get("x", 0)), int(st.get("y", 0))
        if QGuiApplication.screenAt(QPoint(x + 20, y + 20)) is None:
            g = monitors.main_screen(self.s).availableGeometry()
            x, y = g.x() + g.width() // 2 - w.width() // 2, g.y() + g.height() // 3
        w.move(x, y)
        w.show()
        self.sticker_windows[st["id"]] = w

    def add_sticker(self, path: str) -> None:
        g = monitors.main_screen(self.s).availableGeometry()
        st = new_sticker(path, monitors.main_screen(self.s).name(), g.x() + g.width() // 2 - 120, g.y() + g.height() // 3)
        self.s.stickers.append(st)
        self.s.save()
        self._show_sticker(st)

    def add_sticker_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(None, "Choose a photo", os.path.expanduser("~/Pictures"),
                                              "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif)")
        if path:
            self.add_sticker(path)

    def sticker_changed(self, sid: str) -> None:
        w = self.sticker_windows.get(sid)
        if w is None:
            return
        w.data["x"], w.data["y"] = w.x(), w.y()
        self.s.save()

    def remove_sticker(self, sid: str) -> None:
        w = self.sticker_windows.pop(sid, None)
        if w is not None:
            w.close()
            w.deleteLater()
        self.s.stickers = [st for st in self.s.stickers if st.get("id") != sid]
        self.s.save()

    # ------------------------------------------------------------------ track state
    def target_exe(self) -> str | None:
        """The Windows program whose sound to listen to."""
        if self.s.follow == "apple_music":
            return "applemusic.exe"
        if self.track.app_id:
            return winutil.exe_for_app_id(self.track.app_id)
        svc = self.service()
        return svc.win_exes[0] if svc.win_exes else None

    def _key(self, title: str, artist: str):
        return (norm(title), norm(primary_artist(artist)))

    def update_track(self, title, artist, album, duration, app_id, is_apple) -> None:
        key = self._key(title, artist)
        if key != self.track_key:
            self.seq += 1
            self.track_key = key
            self.track = Track(title=title, artist=artist, album=album, duration=duration,
                               app_id=app_id, is_apple=is_apple, started=time.monotonic(), seq=self.seq)
            self.clock.new_track(key, playing=self.playing)
            self.last_tl_update = None
            self.art_hash_used = ""
            self.lyrics = Lyrics()
            self.window.lyrics.set_lyrics(self.lyrics)
            self.album_next, self.album_next_name = [], ""
            self.am.queue_poke.set()   # Apple Music's queue moved on too
            self.window.set_track(title, artist, album)
            self.update_queue()
            _log.info("now playing: %s / %s / %s (%s)", artist, title, album, app_id)
            self.tray.setToolTip(f"{APP_NAME}\n{title}\n{artist}"[:127])
            self.start_track_job()
            self.update_lyrics_message()
        else:
            t = self.track
            if album and not t.album:
                t.album = album
            if duration and not t.duration:
                t.duration = duration
            if app_id and t.app_id != app_id and not t.app_id.endswith("(ui)"):
                t.app_id = app_id

    def start_track_job(self) -> None:
        if self.demo:
            return
        t = self.track
        t.lyrics_requested = True    # always fetched, so switching to the Lyrics view shows them at once
        self.pool.submit(self._track_job, t.seq, t.title, t.artist, t.album, t.duration, True)

    def _track_job(self, seq, title, artist, album, duration, want_lyrics) -> None:
        hit = None
        try:
            hit = catalog.search_song(title, artist, album)
        except Exception as e:
            _log.info("catalog lookup failed: %s", e)
        self.bridge.job.emit({"kind": "catalog", "seq": seq, "hit": hit})
        # the artist's albums come from Apple's artist number when the song was found
        self.pool.submit(self._albums_job, seq, artist, album or (hit.album if hit else ""),
                         hit.artist_id if hit else 0, hit.artwork_url if hit else None)
        if want_lyrics:
            dur = duration or (hit.duration if hit else None)
            alb = album or (hit.album if hit else "")
            try:
                ly = self.lyrics_provider.fetch(title, artist, alb, dur)
            except Exception as e:
                _log.info("lyrics failed: %s", e)
                ly = Lyrics()
            self.bridge.job.emit({"kind": "lyrics", "seq": seq, "lyrics": ly})

    def _albums_job(self, seq, artist, album, artist_id=0, song_art=None) -> None:
        how = "artist number" if artist_id else "name"
        try:
            albums = catalog.albums_by_artist_id(artist_id) if artist_id else []
            if not albums:
                albums = catalog.artist_albums(artist)
                how = "name"
                # the song search can miss: the exact name albums still carry Apple's artist number
                found_id = catalog.artist_id_of(albums) if not artist_id else 0
                if found_id:
                    by_id = catalog.albums_by_artist_id(found_id)
                    _log.info("artist number %d for %s taken from %d albums found by name, %d albums by number",
                              found_id, artist, len(albums), len(by_id))
                    if by_id:
                        albums, how = by_id, "artist number (from name search)"
        except Exception as e:
            _log.info("album list failed: %s", e)
            albums = []
        cur = catalog.current_album_index(albums, album)
        if cur < 0 and album:
            # a song from outside the artist's own albums still shows its album in the middle
            albums.insert(0, catalog.Album(title=album, year="", artwork_url=catalog.art_size(song_art, 400), url=None))
            cur = 0
        _log.info("albums for %s: %d found by %s, playing album at %d", artist, len(albums), how, cur)
        self.bridge.job.emit({"kind": "albums", "seq": seq, "albums": albums, "current": cur})
        # covers nearest the playing album first
        order = sorted(range(len(albums)), key=lambda i: abs(i - max(cur, 0)))[:16]
        for i in order:
            a = albums[i]
            if not a.artwork_url:
                continue
            data = catalog.fetch_artwork(a.artwork_url)
            if data:
                self.bridge.job.emit({"kind": "album_art", "seq": seq, "index": i, "data": data})

    def _art_job(self, seq, url) -> None:
        data = catalog.fetch_artwork(url)
        self.bridge.job.emit({"kind": "art", "seq": seq, "data": data})

    def on_job(self, msg: dict) -> None:
        try:
            self._on_job(msg)
        except Exception:
            _log.exception("could not use lookup result")

    def _on_job(self, msg: dict) -> None:
        if msg["kind"] == "thumb":
            if msg.get("data"):
                self.window.set_thumb(msg["url"], QImage.fromData(msg["data"]))
            return
        if msg["kind"] == "cover_found":
            # an Up Next song's cover was found (or not): show it, and look up the next songs
            if msg.get("url"):
                for it in self.am_queue_items + self.album_next:
                    if not it.art_url and self.covers.known(it.title, it.artist):
                        it.art_url = self.covers.known(it.title, it.artist)
            self.update_queue()
            return
        if msg.get("seq") != self.track.seq:
            return  # result for a song that's no longer playing
        kind = msg["kind"]
        if kind == "album_tracks":
            t = self.history.current()
            if t is not None:
                self.album_next = album_up_next(msg["tracks"], self.track.title, t.track_number, t.disc_number)
                self.album_next_name = self.track.album or t.album
                self.update_queue()
            return
        if kind == "catalog":
            hit = msg["hit"]
            self.track.catalog_hit = hit
            self._remember_track(hit)
            if hit is not None:
                if not self.track.duration and hit.duration:
                    self.track.duration = hit.duration
                if not self.track.album and hit.album:
                    self.track.album = hit.album
        elif kind == "lyrics":
            ly: Lyrics = msg["lyrics"]
            self.lyrics = ly
            if ly.duration and not self.track.duration:
                self.track.duration = ly.duration
            self.track.lyrics_done = True
            self.window.lyrics.set_lyrics(ly)
            self.update_lyrics_message()
            _log.info("lyrics: %s (%d lines)", ly.source or "none", len(ly.times))
            self.wake()
        elif kind == "art":
            if msg.get("data") and not self.track.art_applied:
                self.apply_art(msg["data"], "catalog")
        elif kind == "albums":
            self.window.albums.set_albums(msg["albums"], msg.get("current", -1))
        elif kind == "album_art":
            img = QImage.fromData(msg["data"])
            if not img.isNull():
                self.window.albums.set_album_art(msg["index"], img)

    def apply_art(self, data: bytes, art_hash: str) -> None:
        img = QImage.fromData(data)
        if img.isNull():
            return
        self.art_hash_used = art_hash
        self.track.art_applied = True
        self.cover = img
        if self.s.use_album_colors:
            rgb = image_to_rgb_array(img)
            self.set_palette(extract_palette(rgb) if rgb is not None else list(DEFAULT_PALETTE))
        self.window.set_cover(img)
        self.wallpaper.set_cover(img)
        self.wake()
        if self.settings_win is not None:
            self.settings_win._backdrop = None
            self.settings_win.update()
        self._tray_glow = -1.0

    def set_palette(self, palette) -> None:
        self.palette = palette
        sats = [max(c) - min(c) for c in palette] or [1.0]
        self.palette_color = float(min(1.0, max(sats) * 2.2))
        current = self.current_lut()
        self.lut_from = current
        self.lut_to = build_lut(palette)
        self.lut_mix = 0.0
        self.accent = accent_color(palette)
        acc = QColor.fromRgbF(*self.accent)
        self.window.lyrics.set_accent(self.accent)
        self.window.set_accent(acc)
        self.wallpaper.set_palette(palette)
        self.qapp.setStyleSheet(stylesheet(acc))
        if self.settings_win is not None:
            self.settings_win.set_accent(self.accent)
        self._tray_glow = -1.0

    def apply_palette_settings(self) -> None:
        if not self.s.use_album_colors:
            self.set_palette([hex_to_rgb(self.s.custom_color)])
        elif self.cover is not None:
            rgb = image_to_rgb_array(self.cover)
            self.set_palette(extract_palette(rgb) if rgb is not None else list(DEFAULT_PALETTE))
        else:
            self.set_palette(list(DEFAULT_PALETTE))

    def current_lut(self) -> np.ndarray:
        if self.lut_mix >= 1.0:
            return self.lut_to
        k = self.lut_mix
        return self.lut_from * (1 - k) + self.lut_to * k

    def set_playing(self, playing: bool) -> None:
        if playing != self.playing:
            self.playing = playing
            if not playing:
                self._paused_at = time.monotonic()
            self.clock.set_playing(playing)
            self.wake()

    # ------------------------------------------------------------------ inputs
    def on_snapshot(self, snap: MediaSnapshot) -> None:
        try:
            self._on_snapshot(snap)
        except Exception:
            _log.exception("could not use media info")

    def _on_snapshot(self, snap: MediaSnapshot) -> None:
        now = time.monotonic()
        self.snap_last = snap
        self.snap_time = now
        am_fresh = self.am_last is not None and now - self.am_time < 1.5 and bool(self.am_last.title)
        if snap.has_track:
            self.update_track(snap.title, snap.artist, snap.album, snap.duration, snap.app_id, snap.is_apple_music)
            self.set_playing(snap.playing)
            if snap.art and snap.art_hash != self.art_hash_used:
                self.apply_art(snap.art, snap.art_hash)
            use_timeline = snap.timeline_updated is not None and not (snap.is_apple_music and am_fresh)
            if use_timeline and snap.timeline_updated != self.last_tl_update:
                self.last_tl_update = snap.timeline_updated
                pos = snap.timeline_position or 0.0
                updated = snap.timeline_updated
                if updated.tzinfo is None:
                    updated = updated.replace(tzinfo=_dt.timezone.utc)
                if snap.playing:
                    age = (_dt.datetime.now(_dt.timezone.utc) - updated).total_seconds()
                    if 0 <= age < 24 * 3600:
                        pos += age
                self.clock.observe_exact(pos)
        elif not am_fresh:
            self.set_playing(False)

    def on_am_reading(self, r: AMReading) -> None:
        try:
            self._on_am_reading(r)
        except Exception:
            _log.exception("could not use Apple Music window reading")

    def _on_am_reading(self, r: AMReading) -> None:
        now = time.monotonic()
        self.am_last = r
        self.am_time = now
        if not r.title:
            return
        smtc_has_apple = (self.snap_last is not None and self.snap_last.has_track
                          and self.snap_last.is_apple_music and now - self.snap_time < 2.0)
        if not smtc_has_apple and (self.s.follow == "apple_music" or not (self.snap_last and self.snap_last.has_track)):
            self.update_track(r.title, r.artist, r.album, None, "AppleMusic (ui)", True)
            if r.paused is not None:
                self.set_playing(not r.paused)
        if not self.track.is_apple or norm(r.title) != norm(self.track.title):
            return
        if not self.track.logged_ui:
            self.track.logged_ui = True
            _log.info("Apple Music window: value=%s max=%s time=%s remaining=%s paused=%s mini=%s",
                      r.value, r.maximum, r.current_s, r.remaining_s, r.paused, r.mini_player)
        dur = self.track.duration
        if r.current_s is not None:
            self.clock.observe_whole_seconds(r.current_s, r.at_label or r.at)
            if r.remaining_s is not None and not dur:
                self.track.duration = float(r.current_s + r.remaining_s)
        elif r.value is not None and r.maximum and r.maximum > 0:
            if dur and abs(r.maximum - dur) <= 3.0:
                v = r.value
                if abs(v - round(v)) < 1e-6:
                    self.clock.observe_whole_seconds(v, r.at)
                else:
                    self.clock.observe_exact(v, r.at, tolerance=0.4)
            elif dur:
                pos = r.value / r.maximum * dur
                res = dur / r.maximum if r.maximum >= 20 else 0.5
                self.clock.observe_fraction(pos, max(0.25, res), r.at)

    # ------------------------------------------------------------------ frame loop
    def wants_light(self) -> bool:
        return self.s.light_enabled and self.playing and self.track_key is not None

    def wants_lyrics(self) -> bool:
        """The Lyrics view shows the lyrics while it is the view picked, paused or not."""
        return self.window.view == "lyrics" and not self.lyrics.empty

    def wallpaper_moving(self) -> bool:
        """The wallpaper flows while music plays and holds still when paused or turned off."""
        return self.s.wallpaper_enabled and self.playing and self.track_key is not None

    def fps(self) -> int:
        return 30 if (self.s.optimized or self.on_batt) else 60

    def wake(self) -> None:
        if not hasattr(self, "render_timer") or self._quitting:
            return     # still starting up, or on the way out
        interval = 1000 // self.fps()
        if not self.render_timer.isActive() or self.render_timer.interval() != interval:
            self.render_timer.start(interval)

    def lyric_offset(self) -> float:
        key = f"{self.track_key[1]}|{self.track_key[0]}" if self.track_key else ""
        return (self.s.lyrics_offset_ms + int(self.s.song_offsets_ms.get(key, 0))) / 1000.0

    def frame(self) -> None:
        t0 = time.perf_counter()
        try:
            self._frame()
        except Exception:
            _log.exception("frame failed")
        self._frame_stats(t0, time.perf_counter())

    def _frame_stats(self, t0: float, t1: float) -> None:
        """Every 20 seconds of playback, log how evenly frames arrive and how long they take."""
        st = getattr(self, "_fs", None)
        if st is None:
            st = self._fs = {"last": t0, "gaps": [], "work": [], "since": t0}
        gap = t0 - st["last"]
        st["last"] = t0
        if gap < 0.5:   # ignore the pause after the timer was stopped
            st["gaps"].append(gap)
            st["work"].append(t1 - t0)
        if t1 - st["since"] >= 20.0 and len(st["gaps"]) > 30:
            g = sorted(st["gaps"])
            w = sorted(st["work"])
            n = len(g)
            _log.info("frames: %.0f fps, gap avg %.1f ms, 95%% %.1f ms, worst %.1f ms, work avg %.1f ms, 95%% %.1f ms, "
                      "late frames %d of %d", n / max(1e-6, sum(g)), 1000 * sum(g) / n, 1000 * g[int(n * 0.95)],
                      1000 * g[-1], 1000 * sum(w) / n, 1000 * w[int(n * 0.95)],
                      sum(1 for x in g if x > 2.0 / self.fps()), n)
            st["gaps"], st["work"], st["since"] = [], [], t1

    def _frame(self) -> None:
        now = time.monotonic()
        dt = min(0.1, max(0.001, now - self.last_frame))
        self.last_frame = now

        # sound
        a = self.analyzer
        fresh = self.demo or (now - self.audio.last_signal < 1.0)
        if self.demo:
            self._demo_audio(now)
        if fresh:
            lvl, bass = a.level, a.bass
            if a.beat_count != self.last_beat_count:
                self.last_beat_count = a.beat_count
                self.pulse = max(self.pulse, a.last_beat_strength)
        else:
            lvl = 0.5 + 0.12 * math.sin(now * 1.3)
            bass = lvl
        up, down = 1 - math.exp(-dt / 0.06), 1 - math.exp(-dt / 0.35)
        self.energy += (lvl - self.energy) * (up if lvl > self.energy else down)
        self.bass += (bass - self.bass) * (up if bass > self.bass else down)
        self.pulse *= math.exp(-dt / 0.18)
        react = self.s.beat_reaction / 100.0
        drift = self.s.drift_speed / 100.0
        self.phase = (self.phase + dt * (0.004 + 0.05 * drift) * (0.4 + self.energy + 0.8 * self.pulse)) % 1.0
        self.wave_phase = (self.wave_phase + dt * (0.15 + 1.1 * drift) * (0.5 + self.energy)) % 1000.0
        self.spark_travel = (getattr(self, "spark_travel", 0.0) + dt * (10.0 + 26.0 * self.energy)) % 1.0e7
        if self.lut_mix < 1.0:
            self.lut_mix = min(1.0, self.lut_mix + dt / 1.2)

        w = self.window
        busy = False
        if w.isMinimized() or not w.isVisible():
            # nothing to draw: keep only the light's fade honest so it starts fresh later
            self.fade = 0.0
            w.light.clear()
            self.render_timer.stop()
            return
        # wallpaper, the window's background
        self.wallpaper.set_look(self.s.wallpaper_style, self.s.wallpaper_motion / 100.0)
        moving = self.wallpaper_moving()
        if self.wallpaper.tick(w.width(), w.height(), moving, self.bass, self.energy, dt,
                               fps=15 if (self.s.optimized or self.on_batt) else 30):
            w.set_scene(self.wallpaper.frame)
        busy |= moving
        # lyrics
        w.lyrics.tick(self.clock.position() + self.lyric_offset(), self.wants_lyrics(), dt, self.pulse * react)
        busy |= w.view == "lyrics" and w.lyrics.needs_frames()
        # Now Playing, the queue and the cover flow
        busy |= w.tick(self.clock.position(), self.track.duration, self.playing, self.energy, dt)
        busy |= self.playing

        # edge light
        target = 1.0 if self.wants_light() else 0.0
        tau = 0.35 if target > self.fade else 0.7
        self.fade += (target - self.fade) * (1.0 - math.exp(-dt / tau))
        if self.fade < 0.004 and target == 0.0:
            self.fade = 0.0
            w.light.clear()
        else:
            busy = True
            base = float(self.s.thickness)
            style = self.s.style
            if style == "pulse":
                thick = base * (0.35 + 0.75 * self.bass * (0.3 + 0.7 * react) + 0.45 * self.pulse * react)
            else:
                thick = base * (0.62 + 0.28 * self.energy + 0.5 * self.pulse * react)
            intensity = (self.s.brightness / 100.0) * self.fade * min(1.0, 0.55 + 0.3 * self.energy + 0.35 * self.pulse * react)
            p = FrameParams(thickness=thick, base_thickness=base, intensity=intensity, phase=self.phase,
                            wave_phase=self.wave_phase, energy=self.energy, pulse=self.pulse * react,
                            bass=self.bass, time=now, style=style, color=self.palette_color,
                            travel=getattr(self, "spark_travel", 0.0))
            w.light.render(p, self.current_lut())
        if not busy:
            self.render_timer.stop()

    def on_window_resized(self) -> None:
        self.configure_light()
        self.size_lyrics()
        self.wake()

    def housekeeping(self) -> None:
        try:
            self._housekeeping()
        except Exception:
            _log.exception("housekeeping failed")

    def _housekeeping(self) -> None:
        self._house_n += 1
        now = time.monotonic()
        if self._house_n % 20 == 1:
            was = self.on_batt
            self.on_batt = system.on_battery()
            if was != self.on_batt:
                self.wake()
        t = self.track
        if (t.seq and not t.art_applied and not t.art_requested and now - t.started > 2.5
                and t.catalog_hit is not None and getattr(t.catalog_hit, "artwork_url", None)):
            t.art_requested = True
            self.pool.submit(self._art_job, t.seq, t.catalog_hit.artwork_url)
        if self._house_n % 6 == 0 and not self.demo:
            self._check_for_update()
        if not self.demo and self.playing and now - self.snap_time > 5.0 and now - self.am_time > 5.0:
            self.set_playing(False)
        if (self.wants_light() or self.playing) and not self.render_timer.isActive():
            self.wake()
        if self._house_n % 4 == 0 and not self.track_key:
            self.update_lyrics_message()    # a missing permission on the Mac shows up here
        if self.window.queue_shown and self._house_n % 8 == 0:
            # picks up where earlier lookups stopped
            self.look_up_covers((self.am_queue_items or self.album_next) + [e.item() for e in self.history.recent(30)])
        # audio health in the log: often at first, then now and then
        every = 15 if now - self._started < 180 else 300
        if now - self._last_audio_log > every:
            self._last_audio_log = now
            a = self.analyzer
            _log.info("audio: source=%s playing=%s heard %.1fs ago level=%.2f beats=%d %s",
                      self.audio.source, self.playing, now - self.audio.last_signal if self.audio.last_signal else -1,
                      a.level, a.beat_count, self.audio.error)

    UPDATE_HANDOVER_WAIT = 30.0

    def _check_for_update(self) -> None:
        """An update.zip next to the app means a new version is ready: start the new copy, and
        quit only when it says hello (see run). Starting it first means a blocked start (Smart App
        Control) leaves this copy running instead of leaving no Glowbeat at all. The Mac app is
        updated by replacing it from a new Glowbeat.dmg instead."""
        if not system.IS_WINDOWS:
            return
        if self.update_gave_up:
            return
        if self.update_launched_at:
            if time.monotonic() - self.update_launched_at > self.UPDATE_HANDOVER_WAIT:
                _log.warning("the new copy did not say hello within %.0fs, staying on this one until the "
                             "next start", self.UPDATE_HANDOVER_WAIT)
                self.update_launched_at = 0.0
                self.update_gave_up = True
            return
        app_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if not (os.path.exists(os.path.join(app_dir, "update.zip"))
                or (data_dir() / "update.zip").exists()):
            return
        _log.info("update found, starting the new copy first")
        how = start_new_copy(app_dir)
        if how:
            _log.info("new copy started through %s, waiting for it to take over", how)
            self.update_launched_at = time.monotonic()
        else:
            _log.warning("could not start the new copy, staying on this one until the next start")
            self.update_gave_up = True

    def hand_over_for_update(self) -> bool:
        """True when a copy this one started for an update is the one saying hello."""
        return bool(self.update_launched_at)

    def pulse_tray(self) -> None:
        if not self.s.tray_pulse or not self.playing:
            glow = 0.45
        else:
            glow = min(1.0, 0.3 + 0.4 * self.energy + 0.6 * self.pulse)
        if abs(glow - self._tray_glow) > 0.06:
            self._tray_glow = glow
            self.tray.setIcon(ring_icon(self.cover, self.accent, glow=glow))

    # ------------------------------------------------------------------ status for settings
    def audio_devices(self) -> list[str]:
        return system.output_devices()

    def audio_status(self) -> str:
        if self.demo:
            return "demo"
        heard = time.monotonic() - self.audio.last_signal if self.audio.last_signal else None
        s = self.audio.source
        if heard is not None and heard < 2:
            return f"{s}, sound coming in"
        return f"{s}, no sound yet" + (f" ({self.audio.error})" if self.audio.error else "")

    def open_logs(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(data_dir())))

    # ------------------------------------------------------------------ tray menu
    def build_menu(self) -> None:
        m = self.menu
        m.clear()
        self.now_action = m.addAction("Nothing playing")
        self.now_action.setEnabled(False)
        m.addAction(f"Show {APP_NAME}").triggered.connect(self.show_window)
        m.addSeparator()
        self.toggle_actions = {}
        for name, label in (("light_enabled", "Edge light"), ("wallpaper_enabled", "Moving wallpaper")):
            a = m.addAction(label)
            a.setCheckable(True)
            a.toggled.connect(lambda v, n=name: self.change(n, v))
            self.toggle_actions[name] = a
        m.addSeparator()
        style_menu = m.addMenu("Light style")
        self.style_group = QActionGroup(style_menu)
        self.style_actions = {}
        for k in STYLES:
            a = style_menu.addAction(STYLE_LABELS[k])
            a.setCheckable(True)
            self.style_group.addAction(a)
            a.triggered.connect(lambda _c=False, k=k: self.change("style", k))
            self.style_actions[k] = a
        place_menu = m.addMenu("Light goes")
        self.place_group = QActionGroup(place_menu)
        self.place_actions = {}
        for k in PLACEMENTS:
            a = place_menu.addAction(PLACEMENT_LABELS[k])
            a.setCheckable(True)
            self.place_group.addAction(a)
            a.triggered.connect(lambda _c=False, k=k: self.change("placement", k))
            self.place_actions[k] = a
        self.monitor_menu = m.addMenu("Main monitor")
        timing = m.addMenu("Lyrics timing (this song)")
        timing.addAction("Lyrics are late: show them 0.25s sooner").triggered.connect(lambda: self.nudge_song(+250))
        timing.addAction("Lyrics are early: show them 0.25s later").triggered.connect(lambda: self.nudge_song(-250))
        timing.addAction("Reset this song").triggered.connect(lambda: self.nudge_song(None))
        m.addAction("Add a sticker...").triggered.connect(self.add_sticker_dialog)
        m.addSeparator()
        m.addAction("Settings").triggered.connect(self.open_settings)
        m.addSeparator()
        m.addAction(f"Quit {APP_NAME}").triggered.connect(self.quit)

    def refresh_menu(self) -> None:
        for name, a in self.toggle_actions.items():
            a.blockSignals(True)
            a.setChecked(bool(getattr(self.s, name)))
            a.blockSignals(False)
        self.style_actions[self.s.style].setChecked(True)
        self.place_actions[self.s.placement].setChecked(True)
        self.monitor_menu.clear()
        grp = QActionGroup(self.monitor_menu)
        main = monitors.main_screen(self.s)
        for sc in sorted(QGuiApplication.screens(), key=monitors.number):
            a = self.monitor_menu.addAction(monitors.label(sc))
            a.setCheckable(True)
            a.setChecked(sc.name() == main.name())
            grp.addAction(a)
            a.triggered.connect(lambda _c=False, k=sc.name(): self.change("main_screen", k))
        self.monitor_menu.addSeparator()
        self.monitor_menu.addAction("Identify monitors").triggered.connect(self.identify_monitors)
        if self.track_key:
            state = "" if self.playing else " (paused)"
            label = f"{self.track.title} by {self.track.artist}{state}"
            self.now_action.setText(label if len(label) < 70 else label[:67] + "...")
        else:
            self.now_action.setText("Nothing playing" if self.s.follow == "any" else f"Waiting for {self.service().name}")

    def on_tray_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.show_window()

    def nudge_song(self, delta_ms) -> None:
        if not self.track_key:
            return
        key = f"{self.track_key[1]}|{self.track_key[0]}"
        if delta_ms is None:
            self.s.song_offsets_ms.pop(key, None)
        else:
            self.s.song_offsets_ms[key] = int(self.s.song_offsets_ms.get(key, 0)) + delta_ms
        self.s.clamp()
        self.s.save()

    def open_settings(self) -> None:
        from .settings_window import SettingsWindow
        if self.settings_win is not None and self.settings_win.isVisible():
            self.settings_win.raise_()
            self.settings_win.activateWindow()
            return
        self.settings_win = SettingsWindow(self)
        sc = monitors.main_screen(self.s)
        g = sc.availableGeometry()
        self.settings_win.move(g.x() + (g.width() - self.settings_win.width()) // 2,
                               g.y() + (g.height() - self.settings_win.height()) // 2)
        self.settings_win.show()
        self.settings_win.raise_()
        self.settings_win.activateWindow()

    def change(self, name: str, value) -> None:
        if getattr(self.s, name, None) == value:
            return
        setattr(self.s, name, value)
        self.s.clamp()
        self.on_setting_changed(name)

    def on_setting_changed(self, name: str) -> None:
        self.s.save()
        if name in ("thickness", "placement"):
            self.configure_light()
        if name in ("use_album_colors", "custom_color"):
            self.apply_palette_settings()
        if name == "lyrics_size":
            self.size_lyrics()
        if name == "main_screen" and self.window.isVisible():
            self.place_window(full_screen=self.window.isFullScreen())
        if name == "view":
            self.window.set_view(self.s.view)
        if name == "queue_shown":
            self.window.set_queue_shown(self.s.queue_shown)
            if self.s.queue_shown:
                self.am.queue_poke.set()
        if name in ("audio_device", "follow"):
            self.audio.restart()
        if name == "follow":
            _log.info("now following %s", self.service().name)
            self.am_queue_items = []           # Apple Music's list belongs to Apple Music only
            self.window.empty_next = ""
            self.window.service_name = self.service().name
            self.update_queue()
            self.update_lyrics_message()
        if name == "start_with_windows":
            system.set_start_at_login(self.s.start_with_windows)
        self.wake()

    def choose_service(self, key: str) -> None:
        """Picked in the window's first start picker (or Settings)."""
        self.s.service_chosen = True
        if self.s.follow == key:
            self.s.save()
        else:
            self.change("follow", key)
        self.window.hide_service_picker()

    def quit(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        _log.info("quitting")
        self.s.save()
        self.media.stop()
        self.am.stop()
        self.audio.stop()
        self.render_timer.stop()
        self.window.hide()
        if self.settings_win is not None:
            self.settings_win.close()
        for w in self.sticker_windows.values():
            w.hide()
        self.tray.hide()
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.qapp.quit()

    # ------------------------------------------------------------------ demo mode
    def _demo_init(self) -> None:
        from .lyrics import parse_lrc
        self.update_track("Demo Song", "Glowbeat", "Preview", 180.0, "demo", False)
        self.set_playing(True)
        lrc = "\n".join(f"[00:{2 + 3 * i:02d}.00]This is line number {i + 1} of the demo lyrics" for i in range(18))
        self.lyrics = parse_lrc(lrc)
        self.window.lyrics.set_lyrics(self.lyrics)
        self.update_lyrics_message()
        self.set_palette([(1.0, 0.35, 0.55), (0.35, 0.5, 1.0), (1.0, 0.75, 0.3)])
        self._demo_t0 = time.monotonic()
        self._demo_beat = -1

    def _demo_audio(self, now: float) -> None:
        t = now - self._demo_t0
        beat = int(t / 0.5)
        a = self.analyzer
        a.level = 0.55 + 0.35 * abs(math.sin(t * 0.7))
        a.bass = 0.5 + 0.4 * math.exp(-((t % 0.5) / 0.12))
        if beat != self._demo_beat:
            self._demo_beat = beat
            a.beat_count += 1
            a.last_beat_strength = 1.0 if beat % 4 == 0 else 0.7


def start_new_copy(app_dir: str, popen=None, executable: str | None = None) -> str:
    """Start another Glowbeat for an update. Returns how it was started, or "" when every way failed.

    The installed Glowbeat.exe goes through explorer.exe, the same way a Start menu launch does,
    because Smart App Control can block Glowbeat.exe started straight from Python (WinError 4551).
    A copy run from source starts its own pythonw, with explorer.exe as the fallback."""
    import subprocess
    popen = popen or subprocess.Popen
    exe = executable or sys.executable
    explorer = os.path.join(os.environ.get("SystemRoot") or r"C:\Windows", "explorer.exe")
    if os.path.basename(exe).lower() == "glowbeat.exe":
        attempts = [("explorer.exe", [explorer, exe])]
    else:
        if exe.lower().endswith("python.exe") and os.path.exists(exe[:-10] + "pythonw.exe"):
            exe = exe[:-10] + "pythonw.exe"
        script = os.path.join(app_dir, "run_glowbeat.pyw")
        attempts = [(os.path.basename(exe), [exe, script]), ("explorer.exe", [explorer, script])]
    for how, cmd in attempts:
        try:
            popen(cmd, close_fds=True, creationflags=0x00000008 | 0x00000200)   # detached
            return how
        except OSError as e:
            _log.warning("starting the new copy through %s failed: %s", how, e)
    return ""


def run(demo: bool = False) -> int:
    from PySide6.QtNetwork import QLocalServer, QLocalSocket

    if sys.platform == "win32":
        # its own taskbar button and icon, instead of being grouped with Python
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Glowbeat.Glowbeat")
        except Exception as e:
            _log.info("could not set the taskbar identity: %s", e)
    QApplication.setQuitOnLastWindowClosed(False)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)

    server_name = f"{APP_NAME}-{os.environ.get('USERNAME', 'user')}"
    sock = QLocalSocket()
    sock.connectToServer(server_name)
    if sock.waitForConnected(300):
        sock.write(b"hello " + APP_VERSION.encode())
        sock.flush()
        reply = b""
        if sock.waitForReadyRead(1500):
            reply = bytes(sock.readAll())
        if reply.startswith(b"stay"):
            _log.info("already running, showing the window of the running copy")
            return 0
        # an older Glowbeat is running: replace it
        _log.info("replacing an older running copy (%r)", reply)
        sock.disconnectFromServer()
        if not reply.startswith(b"bye"):
            n = winutil.terminate_other_instances()
            _log.info("stopped %d older copies", n)
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            probe = QLocalSocket()
            probe.connectToServer(server_name)
            if not probe.waitForConnected(150):
                break
            probe.disconnectFromServer()
            time.sleep(0.2)
    QLocalServer.removeServer(server_name)
    server = QLocalServer()
    server.listen(server_name)

    if not QSystemTrayIcon.isSystemTrayAvailable():
        _log.warning("system tray not available")
    gb = GlowbeatApp(app, demo=demo)

    def version_tuple(v: str):
        try:
            return tuple(int(x) for x in v.strip().split("."))
        except ValueError:
            return (0,)

    def on_message(c):
        msg = bytes(c.readAll())
        if msg.startswith(b"hello "):
            theirs = msg[6:].decode("ascii", "ignore")
            if version_tuple(theirs) > version_tuple(APP_VERSION) or gb.hand_over_for_update():
                _log.info("the updated Glowbeat (%s) is running, handing over", theirs)
                c.write(b"bye")
                c.flush()
                c.waitForBytesWritten(300)
                QTimer.singleShot(100, gb.quit)
                return
            c.write(b"stay")
            c.flush()
        gb.show_window()   # starting Glowbeat again brings its window forward

    def on_new_connection():
        c = server.nextPendingConnection()
        if c is not None:
            c.readyRead.connect(lambda: on_message(c))
    server.newConnection.connect(on_new_connection)
    return app.exec()
