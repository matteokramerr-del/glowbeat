"""Reads what's playing from Windows media controls (the same info as the Win+K / volume flyout).

Apple Music for Windows, Spotify and browsers all report here. Runs on its
own thread and hands snapshots to the app.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import queue
import threading
import time
from dataclasses import dataclass

from . import log
from .text import clean, split_apple_music_subtitle

_log = log.get("smtc")

APPLE_IDS = ("applemusic", "itunes")


def is_apple_music_id(app_id: str) -> bool:
    a = (app_id or "").lower()
    return any(k in a for k in APPLE_IDS)


@dataclass
class MediaSnapshot:
    app_id: str = ""
    is_apple_music: bool = False
    title: str = ""
    artist: str = ""
    album: str = ""
    playing: bool = False
    duration: float | None = None
    timeline_position: float | None = None
    timeline_updated: _dt.datetime | None = None
    art: bytes | None = None
    art_hash: str = ""

    @property
    def key(self) -> tuple:
        return (self.app_id, self.title, self.artist)

    @property
    def has_track(self) -> bool:
        return bool(self.title)


def _timeline_valid(tl) -> bool:
    try:
        upd = tl.last_updated_time
        end = tl.end_time.total_seconds()
        return end > 1.0 and upd is not None and upd.year >= 2000
    except Exception:
        return False


class MediaWatcher:
    POLL = 0.3

    def __init__(self, follow=lambda: "apple_music", on_snapshot=lambda snap: None):
        self.follow = follow
        self.on_snapshot = on_snapshot
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.error = ""
        self.available = True
        self.commands: queue.Queue = queue.Queue()

    def send(self, cmd: str) -> None:
        """playpause, next or prev, sent to the app that is playing."""
        self.commands.put(cmd)

    def _run_commands(self, session) -> None:
        while True:
            try:
                cmd = self.commands.get_nowait()
            except queue.Empty:
                return
            if session is None:
                continue
            try:
                if cmd == "playpause":
                    session.try_toggle_play_pause_async().get()
                elif cmd == "next":
                    session.try_skip_next_async().get()
                elif cmd == "prev":
                    session.try_skip_previous_async().get()
                elif cmd == "play":
                    session.try_play_async().get()
                elif cmd == "pause":
                    session.try_pause_async().get()
                elif cmd.startswith(("skip:", "back:")):
                    # jump to a song in the queue by stepping through it
                    n = max(0, min(30, int(cmd.split(":")[1])))
                    for k in range(n):
                        if cmd.startswith("skip:"):
                            session.try_skip_next_async().get()
                        else:
                            session.try_skip_previous_async().get()
                        if k < n - 1:
                            time.sleep(0.32)
            except Exception as e:
                _log.info("media command %s failed: %s", cmd, e)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="media", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    # ------------------------------------------------------------------
    def _choose(self, mgr, sessions):
        apple = [s for s in sessions if is_apple_music_id(s.source_app_user_model_id)]
        follow = self.follow()
        if follow == "apple_music":
            return apple[0] if apple else None
        playing = []
        for s in sessions:
            try:
                if int(s.get_playback_info().playback_status) == 4:
                    playing.append(s)
            except Exception:
                pass
        if follow != "any":
            # one service: its desktop app first, then a browser tab when it has a web player
            from . import services
            svc = services.get(follow)
            own = [s for s in sessions if any(k in (s.source_app_user_model_id or "").lower() for k in svc.win_ids)]
            web = [s for s in sessions if svc.web_hosts and services.is_browser_id(s.source_app_user_model_id)]
            for group in (own, web):
                live = [s for s in group if s in playing]
                if live:
                    return live[0]
            return (own or web or [None])[0]
        for s in playing:
            if is_apple_music_id(s.source_app_user_model_id):
                return s
        cur = mgr.get_current_session()
        cur_id = cur.source_app_user_model_id if cur is not None else None
        for s in playing:
            if s.source_app_user_model_id == cur_id:
                return s
        if playing:
            return playing[0]
        if cur is not None:
            return cur
        return apple[0] if apple else None

    def _read_art(self, props) -> bytes | None:
        from winrt.windows.storage.streams import Buffer, InputStreamOptions
        ref = props.thumbnail
        if ref is None:
            return None
        stream = ref.open_read_async().get()
        try:
            size = int(stream.size)
            if size <= 0 or size > 25_000_000:
                return None
            buf = Buffer(size)
            result = stream.read_async(buf, size, InputStreamOptions.READ_AHEAD).get()
            data = bytes(result)
            n = int(result.length)
            return data[:n] if n else data
        finally:
            try:
                stream.close()
            except Exception:
                pass

    def _run(self) -> None:
        try:
            from winrt.windows.media.control import (
                GlobalSystemMediaTransportControlsSessionManager as Manager,
            )
        except Exception as e:
            self.error = f"Windows media controls unavailable: {e}"
            self.available = False
            _log.error(self.error)
            return
        try:
            from winrt.runtime import MTA, init_apartment
            init_apartment(MTA)
        except Exception:
            pass  # already initialised, fine

        mgr = None
        last_key = None
        last_art_hash = ""
        art_checks: list[float] = []
        last_art: bytes | None = None
        while not self._stop.is_set():
            try:
                if mgr is None:
                    mgr = Manager.request_async().get()
                sessions = list(mgr.get_sessions())
                s = self._choose(mgr, sessions)
                self._run_commands(s)
                snap = MediaSnapshot()
                if s is not None:
                    snap.app_id = s.source_app_user_model_id or ""
                    snap.is_apple_music = is_apple_music_id(snap.app_id)
                    info = s.get_playback_info()
                    snap.playing = int(info.playback_status) == 4
                    props = s.try_get_media_properties_async().get()
                    if props is not None:
                        title = clean(props.title)
                        artist_raw = clean(props.artist)
                        album_raw = clean(props.album_title)
                        if snap.is_apple_music:
                            artist, album = split_apple_music_subtitle(artist_raw, album_raw)
                        else:
                            artist, album = artist_raw or clean(props.album_artist), album_raw
                        snap.title, snap.artist, snap.album = title, artist, album
                    tl = s.get_timeline_properties()
                    if _timeline_valid(tl):
                        snap.duration = max(0.0, tl.end_time.total_seconds() - tl.start_time.total_seconds())
                        snap.timeline_position = tl.position.total_seconds()
                        snap.timeline_updated = tl.last_updated_time
                    elif tl is not None:
                        try:
                            end = tl.end_time.total_seconds()
                            if end > 1.0:
                                snap.duration = end
                        except Exception:
                            pass

                    now = time.monotonic()
                    if snap.key != last_key:
                        last_key = snap.key
                        art_checks = [now, now + 1.2, now + 3.5]
                        last_art = None
                    if art_checks and now >= art_checks[0] and props is not None:
                        art_checks.pop(0)
                        try:
                            data = self._read_art(props)
                        except Exception as e:
                            _log.debug("thumbnail read failed: %s", e)
                            data = None
                        if data:
                            h = hashlib.sha1(data).hexdigest()
                            if h != last_art_hash:
                                last_art_hash = h
                                last_art = data
                    snap.art = last_art
                    snap.art_hash = last_art_hash if last_art else ""
                self.error = ""
                self.on_snapshot(snap)
            except Exception as e:
                self.error = str(e)
                _log.warning("media watcher problem: %s", e)
                mgr = None
                self._stop.wait(2.0)
                continue
            # wake early when a button was pressed
            try:
                cmd = self.commands.get(timeout=self.POLL)
                self.commands.put(cmd)
            except queue.Empty:
                pass
            if self._stop.is_set():
                break


def dump_sessions() -> list[dict]:
    """Everything Windows reports, for the diagnose command."""
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager
    mgr = Manager.request_async().get()
    out = []
    for s in mgr.get_sessions():
        d = {"app_id": s.source_app_user_model_id}
        try:
            info = s.get_playback_info()
            d["status"] = int(info.playback_status)
            c = info.controls
            d["can_seek"] = bool(c.is_playback_position_enabled)
        except Exception as e:
            d["status_error"] = str(e)
        try:
            p = s.try_get_media_properties_async().get()
            d.update(title=p.title, artist=p.artist, album=p.album_title, album_artist=p.album_artist,
                     has_thumbnail=p.thumbnail is not None)
        except Exception as e:
            d["props_error"] = str(e)
        try:
            tl = s.get_timeline_properties()
            d.update(position=tl.position.total_seconds(), start=tl.start_time.total_seconds(),
                     end=tl.end_time.total_seconds(), last_updated=str(tl.last_updated_time))
        except Exception as e:
            d["timeline_error"] = str(e)
        out.append(d)
    return out
