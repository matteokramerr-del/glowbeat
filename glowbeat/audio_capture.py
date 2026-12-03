"""Hears the music so the light can follow the beat. Never touches the microphone.

Order of preference:
  1. Only the music app's own sound (process loopback). Works with any
     speakers, headphones or Bluetooth driver and ignores other sounds.
  2. Everything an output device plays (device loopback). If the chosen
     device is silent while music plays, every output is checked and the
     one that actually carries sound is used.
"""
from __future__ import annotations

import threading
import time

import numpy as np

from . import log, winutil
from .analysis import BeatAnalyzer, to_mono

_log = log.get("audio")

SILENT_PEAK = 1e-4


def list_loopback_devices() -> list[str]:
    try:
        import pyaudiowpatch as pyaudio
    except ImportError:
        return []
    p = pyaudio.PyAudio()
    try:
        return [d["name"] for d in p.get_loopback_device_info_generator()]
    except Exception:
        return []
    finally:
        p.terminate()


class AudioEngine:
    def __init__(self, analyzer: BeatAnalyzer, device_name=lambda: "", target_exe=lambda: None,
                 music_playing=lambda: False):
        self.analyzer = analyzer
        self.device_name = device_name      # user's choice, "" = automatic
        self.target_exe = target_exe        # exe of the app that is playing music
        self.music_playing = music_playing
        self._stop = threading.Event()
        self._restart = threading.Event()
        self._thread: threading.Thread | None = None
        self.last_signal = 0.0
        self.source = "starting"
        self.error = ""
        self._proc_failed: dict[str, float] = {}   # exe -> time when direct capture last failed
        self._proc_fail_count: dict[str, int] = {}
        self._last_session_log = 0.0
        self._preferred_device = ""                 # found by scanning when the default is silent

    # ------------------------------------------------------------------
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="audio", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._restart.set()
        if self._thread:
            self._thread.join(timeout=3)

    def restart(self) -> None:
        self._preferred_device = ""
        self._restart.set()

    def _feed(self, interleaved: np.ndarray, channels: int) -> None:
        mono = to_mono(interleaved, channels)
        if mono.size and float(np.max(np.abs(mono))) > SILENT_PEAK:
            self.last_signal = time.monotonic()
        self.analyzer.feed(mono)

    def _want_process(self) -> str | None:
        if self.device_name():
            return None  # the user picked a device on purpose
        exe = self.target_exe()
        if not exe:
            return None
        failed_at = self._proc_failed.get(exe)
        fails = self._proc_fail_count.get(exe, 0)
        if fails >= 2:
            return None  # direct capture doesn't work with this app here; stay on the output device
        if failed_at and time.monotonic() - failed_at < 300:
            return None
        return exe

    def _mark_failed(self, exe: str) -> None:
        self._proc_failed[exe] = time.monotonic()
        self._proc_fail_count[exe] = self._proc_fail_count.get(exe, 0) + 1

    def _target_pid(self, exe: str) -> int | None:
        """The process that actually plays the app's sound (it can be a helper, not the main window)."""
        root = winutil.find_process(exe)
        try:
            from .procloop import audio_sessions
            sessions = audio_sessions()
        except Exception as e:
            _log.info("could not list audio sessions: %s", e)
            return root
        now = time.monotonic()
        if now - self._last_session_log > 120:
            self._last_session_log = now
            _log.info("programs with sound: %s", ", ".join(f"{x['exe'] or '?'}({x['pid']}, state {x['state']})" for x in sessions))
        stem = exe.lower().replace(".exe", "")
        related = [x for x in sessions if x["exe"] and (x["exe"] == exe or x["exe"].startswith(stem)
                                                        or (stem == "applemusic" and x["exe"].startswith(("amp", "apple"))))]
        active = [x for x in related if x["state"] == 1]
        pick = active or related
        return pick[0]["pid"] if pick else root

    # ------------------------------------------------------------------
    def _run(self) -> None:
        try:
            import comtypes
            try:
                comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
            except OSError:
                pass
        except Exception as e:
            _log.info("comtypes unavailable (%s), direct app capture disabled", e)
        while not self._stop.is_set():
            self._restart.clear()
            exe = self._want_process()
            pid = self._target_pid(exe) if exe and winutil.find_process(exe) else None
            try:
                if exe and pid:
                    self._run_process(exe, pid)
                else:
                    self._run_device()
            except Exception as e:
                self.error = str(e)
                if exe and pid:
                    self._mark_failed(exe)
                    _log.warning("direct capture of %s failed (%s), using an output device instead", exe, e)
                else:
                    _log.warning("audio capture problem: %s", e)
                    self._stop.wait(2.0)

    def _run_process(self, exe: str, pid: int) -> None:
        from .procloop import ProcessLoopback
        cap = ProcessLoopback(pid)
        try:
            self.analyzer.reset(cap.sample_rate)
            self.source = f"{exe} (direct, process {pid})"
            self.error = ""
            opened = time.monotonic()
            heard_any = False
            last_check = opened
            playing_since = None
            while not self._stop.is_set() and not self._restart.is_set():
                data = cap.read(200)
                if data is not None:
                    self._feed(data, cap.channels)
                    if data.size and float(np.max(np.abs(data))) > SILENT_PEAK:
                        heard_any = True  # this stream itself carried sound
                now = time.monotonic()
                if now - last_check > 2.0:
                    last_check = now
                    if self._want_process() != exe or not winutil.find_process(exe):
                        _log.info("music app changed, switching audio source")
                        return
                    if self.music_playing():
                        playing_since = playing_since or now
                    else:
                        playing_since = None
                    # music has been playing for a while and this stream still heard nothing at all
                    if playing_since and not heard_any and now - playing_since > 6.0 and now - opened > 6.0:
                        self._mark_failed(exe)
                        _log.warning("%s plays music but direct capture hears nothing; trying output devices", exe)
                        return
        finally:
            cap.close()

    def _run_device(self) -> None:
        import pyaudiowpatch as pyaudio
        p = pyaudio.PyAudio()
        stream = None
        try:
            dev = self._pick_device(p)
            channels = max(1, int(dev["maxInputChannels"]))
            rate = int(dev["defaultSampleRate"])
            self.analyzer.reset(rate)

            def callback(in_data, frame_count, time_info, status):
                try:
                    self._feed(np.frombuffer(in_data, dtype=np.float32), channels)
                except Exception as cb_err:
                    _log.debug("audio callback error: %s", cb_err)
                return (None, pyaudio.paContinue)

            stream = p.open(format=pyaudio.paFloat32, channels=channels, rate=rate, input=True,
                            input_device_index=dev["index"], frames_per_buffer=1024, stream_callback=callback)
            stream.start_stream()
            self.source = dev["name"]
            self.error = ""
            opened = time.monotonic()
            playing_since = None
            _log.info("listening to output %s (%d ch, %d Hz)", dev["name"], channels, rate)
            while not self._stop.is_set() and not self._restart.is_set():
                self._restart.wait(0.5)
                if not stream.is_active():
                    _log.info("audio stream stopped, reopening")
                    return
                now = time.monotonic()
                if self._want_process() and winutil.find_process(self._want_process()):
                    return  # the music app is running now: listen to it directly
                if self.music_playing():
                    playing_since = playing_since or now
                else:
                    playing_since = None
                silent_for = now - max(self.last_signal, opened, playing_since or now)
                if not self.device_name() and playing_since and silent_for > 5.0:
                    _log.info("no sound on %s while music plays, checking every output", dev["name"])
                    stream.stop_stream()
                    stream.close()
                    stream = None
                    best = self._scan(p)
                    if best and best != dev["name"]:
                        self._preferred_device = best
                        _log.info("music found on %s", best)
                    else:
                        _log.info("no output carries sound right now")
                        self._stop.wait(4.0)
                    return
        finally:
            try:
                if stream is not None:
                    stream.stop_stream()
                    stream.close()
            except Exception:
                pass
            p.terminate()

    def _pick_device(self, p) -> dict:
        wanted = self.device_name() or self._preferred_device
        if wanted:
            for d in p.get_loopback_device_info_generator():
                if d["name"] == wanted:
                    return d
        return p.get_default_wasapi_loopback()

    def _scan(self, p, seconds: float = 1.5) -> str | None:
        """Listen to every output at once and return the loudest one."""
        import pyaudiowpatch as pyaudio
        peaks: dict[str, float] = {}
        streams = []
        for d in p.get_loopback_device_info_generator():
            name, ch = d["name"], max(1, int(d["maxInputChannels"]))
            peaks[name] = 0.0

            def cb(data, n, info, status, name=name, ch=ch):
                try:
                    x = np.frombuffer(data, dtype=np.float32)
                    if x.size:
                        peaks[name] = max(peaks[name], float(np.max(np.abs(x))))
                except Exception:
                    pass
                return (None, pyaudio.paContinue)
            try:
                s = p.open(format=pyaudio.paFloat32, channels=ch, rate=int(d["defaultSampleRate"]), input=True,
                           input_device_index=d["index"], frames_per_buffer=1024, stream_callback=cb)
                s.start_stream()
                streams.append(s)
            except Exception as e:
                _log.info("cannot listen to %s: %s", name, e)
        time.sleep(seconds)
        for s in streams:
            try:
                s.stop_stream()
                s.close()
            except Exception:
                pass
        _log.info("output scan: %s", ", ".join(f"{k}={v:.4f}" for k, v in peaks.items()))
        best = max(peaks.items(), key=lambda kv: kv[1], default=(None, 0.0))
        return best[0] if best[1] > SILENT_PEAK else None
