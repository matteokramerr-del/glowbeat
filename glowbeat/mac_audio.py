"""Hears the music on a Mac so the light can follow the beat. Never touches the microphone.

macOS lets an app hear another app's sound only through ScreenCaptureKit (macOS 13 and newer), which
needs Screen and System Audio Recording permission, asked once. Glowbeat asks for the smallest
possible picture (2 by 2 pixels, twice a second) and only uses the sound.

It listens to the app playing the music (Music, Spotify, or the browser with the web player), and
to everything you hear when that app can't be found. Without permission the light still moves,
just not on the beat.
"""
from __future__ import annotations

import os
import threading
import time

import numpy as np

from . import log

_log = log.get("mac_audio")

SILENT_PEAK = 1e-4
RATE = 48000
NO_PERMISSION = ("Allow Glowbeat in System Settings, Privacy and Security, Screen and System Audio Recording, "
                 "then start Glowbeat again.")


def planar_to_mono(data: bytes, frames: int, channels: int = 2) -> np.ndarray:
    """ScreenCaptureKit hands over float32 samples, one channel after the other."""
    arr = np.frombuffer(data, dtype=np.float32)
    if frames > 0 and channels > 1 and arr.size >= frames * channels:
        return arr[: frames * channels].reshape(channels, frames).mean(axis=0)
    if channels > 1 and arr.size % channels == 0 and frames <= 0:
        return arr.reshape(-1, channels).mean(axis=1)    # interleaved, when the frame count is unknown
    return arr


class MacAudioEngine:
    def __init__(self, analyzer, service=lambda: "apple_music", music_playing=lambda: False,
                 source_bundle=lambda: ""):
        self.analyzer = analyzer
        self.service = service
        self.music_playing = music_playing
        self.source_bundle = source_bundle      # the app the media watcher found playing
        self._stop = threading.Event()
        self._restart = threading.Event()
        self._thread: threading.Thread | None = None
        self.last_signal = 0.0
        self.source = "starting"
        self.error = ""
        self._asked = False
        self._warned = False

    # -- the interface the app uses, the same as the Windows AudioEngine --------
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="audio", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._restart.set()

    def restart(self) -> None:
        self._restart.set()

    def feed(self, mono: np.ndarray) -> None:
        if mono.size and float(np.max(np.abs(mono))) > SILENT_PEAK:
            self.last_signal = time.monotonic()
        self.analyzer.feed(mono.astype(np.float32, copy=False))

    # -- ScreenCaptureKit ----------------------------------------------------
    def _permission(self) -> bool:
        try:
            import Quartz
            if Quartz.CGPreflightScreenCaptureAccess():
                return True
            if not self._asked:
                self._asked = True
                Quartz.CGRequestScreenCaptureAccess()     # macOS shows its own prompt once
            return False
        except Exception as e:
            _log.info("could not check Screen Recording permission: %s", e)
            return True        # try anyway, ScreenCaptureKit reports a refusal itself

    def _shareable(self):
        import ScreenCaptureKit as SCK
        done, box = threading.Event(), {}

        def handler(content, error):
            box["content"], box["error"] = content, error
            done.set()
        SCK.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_(
            True, True, handler)
        if not done.wait(8.0):
            raise RuntimeError("ScreenCaptureKit did not answer")
        if box.get("error") is not None:
            raise RuntimeError(str(box["error"]))
        return box["content"]

    def _open(self, bundle: str):
        import CoreMedia as CM
        import ScreenCaptureKit as SCK
        content = self._shareable()
        displays = list(content.displays() or [])
        if not displays:
            raise RuntimeError("no display to attach the sound capture to")
        apps = [a for a in (content.applications() or []) if bundle and str(a.bundleIdentifier()) == bundle]
        if apps:
            filt = SCK.SCContentFilter.alloc().initWithDisplay_includingApplications_exceptingWindows_(
                displays[0], apps, [])
            source = bundle
        else:
            me = [a for a in (content.applications() or []) if int(a.processID()) == os.getpid()]
            filt = SCK.SCContentFilter.alloc().initWithDisplay_excludingApplications_exceptingWindows_(
                displays[0], me, [])
            source = "everything you hear"
        cfg = SCK.SCStreamConfiguration.alloc().init()
        cfg.setCapturesAudio_(True)
        cfg.setExcludesCurrentProcessAudio_(True)
        cfg.setSampleRate_(RATE)
        cfg.setChannelCount_(2)
        cfg.setWidth_(2)
        cfg.setHeight_(2)
        cfg.setMinimumFrameInterval_(CM.CMTimeMake(1, 2))
        stream = SCK.SCStream.alloc().initWithFilter_configuration_delegate_(filt, cfg, None)
        output = _make_output(self)
        res = stream.addStreamOutput_type_sampleHandlerQueue_error_(output, SCK.SCStreamOutputTypeAudio, None, None)
        ok = res[0] if isinstance(res, tuple) else bool(res)
        if not ok:
            raise RuntimeError(f"could not add the sound output: {res}")
        done, box = threading.Event(), {}

        def started(error):
            box["error"] = error
            done.set()
        stream.startCaptureWithCompletionHandler_(started)
        if not done.wait(8.0):
            raise RuntimeError("the sound capture did not start")
        if box.get("error") is not None:
            raise RuntimeError(str(box["error"]))
        return stream, output, source

    def on_sample_buffer(self, sbuf) -> None:
        """Called by ScreenCaptureKit on its own thread for every block of sound."""
        try:
            import CoreMedia as CM
            bb = CM.CMSampleBufferGetDataBuffer(sbuf)
            if bb is None:
                return
            n = CM.CMBlockBufferGetDataLength(bb)
            res = CM.CMBlockBufferCopyDataBytes(bb, 0, n, None)
            data = res[1] if isinstance(res, tuple) else res
            if not data:
                return
            frames = int(CM.CMSampleBufferGetNumSamples(sbuf))
            self.feed(planar_to_mono(bytes(data), frames, 2))
        except Exception as e:
            if not self._warned:
                self._warned = True
                _log.warning("could not read a block of sound: %s", e)

    def _run(self) -> None:
        while not self._stop.is_set():
            self._restart.clear()
            if not self._permission():
                self.source, self.error = "waiting for permission", NO_PERMISSION
                self._stop.wait(5.0)
                continue
            bundle = self.source_bundle() or ""
            try:
                stream, output, source = self._open(bundle)
            except Exception as e:
                self.error = str(e)
                low = self.error.lower()
                if "declined" in low or "-3801" in low or "not authorized" in low:
                    self.error = NO_PERMISSION
                _log.warning("sound capture unavailable: %s", e)
                self._stop.wait(10.0)
                continue
            self.analyzer.reset(RATE)
            self.source, self.error = f"{source} (ScreenCaptureKit)", ""
            _log.info("listening to %s", source)
            try:
                while not self._stop.is_set() and not self._restart.is_set():
                    self._restart.wait(2.0)
                    if (self.source_bundle() or "") != bundle:
                        _log.info("music app changed, switching audio source")
                        break
            finally:
                try:
                    stream.stopCaptureWithCompletionHandler_(lambda error: None)
                except Exception:
                    pass
                del output


def _make_output(engine):
    """An object ScreenCaptureKit hands sound to. Built on first use, since it needs PyObjC."""
    global _Output
    if _Output is None:
        import objc
        from Foundation import NSObject
        proto = objc.protocolNamed("SCStreamOutput")

        class GlowbeatSoundOutput(NSObject, protocols=[proto]):
            def stream_didOutputSampleBuffer_ofType_(self, stream, sbuf, kind):
                if kind == 1:      # SCStreamOutputTypeAudio
                    eng = getattr(self, "_engine", None)
                    if eng is not None:
                        eng.on_sample_buffer(sbuf)
        _Output = GlowbeatSoundOutput
    out = _Output.alloc().init()
    out._engine = engine
    return out


_Output = None
