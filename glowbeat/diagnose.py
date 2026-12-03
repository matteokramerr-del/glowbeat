"""`python -m glowbeat --diagnose`: prints what Glowbeat can see on this PC."""
from __future__ import annotations

import json
import platform
import sys
import time

from . import APP_VERSION


def _section(name: str) -> None:
    print(f"\n=== {name} ===", flush=True)


def run(seconds: float = 4.0) -> int:
    _section("system")
    print("Glowbeat", APP_VERSION, "| Python", sys.version.split()[0], "|", platform.platform())
    for mod in ("PySide6", "numpy", "pyaudiowpatch", "comtypes", "winrt"):
        try:
            m = __import__(mod)
            print(f"{mod}: ok {getattr(m, '__version__', '')}")
        except Exception as e:
            print(f"{mod}: MISSING ({e})")

    _section("media sessions (Windows media controls)")
    snap_title = snap_artist = snap_album = ""
    snap_dur = None
    try:
        from .smtc import dump_sessions, is_apple_music_id
        from .text import split_apple_music_subtitle
        sessions = dump_sessions()
        if not sessions:
            print("no app is reporting media right now")
        for d in sessions:
            print(json.dumps(d, ensure_ascii=False, default=str))
            if is_apple_music_id(d.get("app_id", "")) and d.get("title"):
                snap_title = d["title"]
                snap_artist, snap_album = split_apple_music_subtitle(d.get("artist", ""), d.get("album", ""))
                if d.get("end", 0) > 1:
                    snap_dur = d["end"]
                print(f"  parsed -> title={snap_title!r} artist={snap_artist!r} album={snap_album!r}")
    except Exception as e:
        print("media controls error:", repr(e))

    _section("Apple Music window (UI Automation)")
    try:
        from .am_ui import AppleMusicUI
        ui = AppleMusicUI()
        ui._init_uia()
        for i in range(6):
            r = ui.read_once()
            if r is None:
                print("Apple Music window not found (is the Apple Music app open?)")
                break
            print(f"title={r.title!r} subtitle={r.subtitle!r} paused={r.paused} value={r.value} max={r.maximum} "
                  f"current={r.current_s} remaining={r.remaining_s} mini={r.mini_player}")
            if not snap_title and r.title:
                snap_title, snap_artist, snap_album = r.title, r.artist, r.album
            time.sleep(0.5)
    except Exception as e:
        print("UI Automation error:", repr(e))

    _section("audio: Apple Music directly")
    try:
        import comtypes
        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        except OSError:
            pass
        from .procloop import ProcessLoopback
        from .winutil import find_process
        import numpy as np
        pid = find_process("applemusic.exe")
        print("AppleMusic.exe pid:", pid)
        if pid:
            cap = ProcessLoopback(pid)
            t0 = time.time()
            peak, blocks = 0.0, 0
            while time.time() - t0 < seconds:
                x = cap.read(200)
                if x is not None:
                    blocks += 1
                    peak = max(peak, float(np.max(np.abs(x))) if x.size else 0.0)
            cap.close()
            print(f"direct capture: {blocks} blocks, peak {peak:.4f}")
    except Exception as e:
        print("direct capture error:", repr(e))

    _section("audio (what your PC is playing)")
    try:
        import pyaudiowpatch as pyaudio
        import numpy as np
        from .analysis import BeatAnalyzer, to_mono
        p = pyaudio.PyAudio()
        try:
            for d in p.get_loopback_device_info_generator():
                print("loopback device:", d["name"])
            dev = p.get_default_wasapi_loopback()
            ch, rate = int(dev["maxInputChannels"]), int(dev["defaultSampleRate"])
            print(f"default: {dev['name']} ({ch} ch, {rate} Hz)")
            an = BeatAnalyzer(rate)
            peaks = []

            def cb(data, n, info, status):
                x = to_mono(np.frombuffer(data, dtype=np.float32), ch)
                peaks.append(float(np.max(np.abs(x))) if x.size else 0.0)
                an.feed(x)
                return (None, pyaudio.paContinue)

            st = p.open(format=pyaudio.paFloat32, channels=ch, rate=rate, input=True,
                        input_device_index=dev["index"], frames_per_buffer=1024, stream_callback=cb)
            st.start_stream()
            t0 = time.time()
            while time.time() - t0 < seconds:
                time.sleep(1.0)
                print(f"  level={an.level:.2f} bass={an.bass:.2f} loud={an.loud_db:.1f}dB beats={an.beat_count} blocks={len(peaks)}")
            st.stop_stream()
            st.close()
            print("max peak:", max(peaks) if peaks else "no audio blocks (nothing playing?)")
        finally:
            p.terminate()
    except Exception as e:
        print("audio error:", repr(e))

    _section("online lookups")
    if snap_title:
        try:
            from . import catalog
            hit = catalog.search_song(snap_title, snap_artist, snap_album)
            print("Apple catalog:", hit)
            dur = snap_dur or (hit.duration if hit else None)
            from .lyrics import LyricsProvider
            ly = LyricsProvider().fetch(snap_title, snap_artist, snap_album or (hit.album if hit else ""), dur)
            print(f"lyrics: source={ly.source or 'none'} lines={len(ly.times)} instrumental={ly.instrumental}")
            for t, line in list(zip(ly.times, ly.lines))[:4]:
                print(f"  [{t:6.2f}] {line}")
        except Exception as e:
            print("lookup error:", repr(e))
    else:
        print("play a song in Apple Music to test lyrics and artwork lookups")
    return 0
