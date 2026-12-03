"""Checks an installed Glowbeat: every library loads and every view can draw. Used by the installer build."""
from __future__ import annotations

import os
import sys
import time
import traceback


def run(report: str) -> int:
    lines = [f"python {sys.version.split()[0]} at {sys.executable}"]
    ok = True

    def step(name, fn):
        nonlocal ok
        t = time.perf_counter()
        try:
            extra = fn()
            lines.append(f"ok   {name} ({(time.perf_counter() - t) * 1000:.0f} ms){'  ' + str(extra) if extra else ''}")
        except Exception:
            ok = False
            lines.append(f"FAIL {name}\n{traceback.format_exc()}")

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    step("numpy", lambda: __import__("numpy").__version__)
    step("ssl", lambda: __import__("ssl").OPENSSL_VERSION)
    if sys.platform == "win32":
        # the trimmed Windows runtime must still carry these standard pieces
        step("sqlite and ctypes", lambda: (__import__("sqlite3").sqlite_version, __import__("ctypes").sizeof(__import__("ctypes").c_void_p)))
    else:
        step("ctypes", lambda: __import__("ctypes").sizeof(__import__("ctypes").c_void_p))
    if sys.platform == "win32":
        step("comtypes", lambda: __import__("comtypes").__version__)
        step("winrt media", lambda: __import__("winrt.windows.media.control", fromlist=["x"]).__name__)
        step("pyaudiowpatch", lambda: __import__("pyaudiowpatch").__name__)
    if sys.platform == "darwin":
        def mac():
            import AppKit  # noqa: F401
            import CoreMedia  # noqa: F401
            import Quartz  # noqa: F401
            import ScreenCaptureKit as SCK
            from .mac_audio import _make_output
            from .mac_media import osascript
            ok, out = osascript("return 6 * 7")
            if not ok or out != "42":
                raise RuntimeError(f"osascript: {out}")
            return f"ScreenCaptureKit {bool(SCK.SCStream)}, sound output {type(_make_output(None)).__name__}"
        step("macOS frameworks", mac)
    holder = {}

    def qt():
        from PySide6 import __version__ as v
        from PySide6.QtWidgets import QApplication
        holder["app"] = QApplication.instance() or QApplication([])
        return f"PySide6 {v}, platform {holder['app'].platformName()}"
    step("qt", qt)

    def views():
        from PySide6.QtGui import QImage

        from .glow import FrameParams, ScreenGlow
        from .lyrics import Lyrics
        from .main_window import MainWindow
        from .palette import build_lut
        from .ui_kit import font
        g = ScreenGlow(1920, 1080, 130, "all")
        p = FrameParams(thickness=56, intensity=1, style="rim", base_thickness=56, energy=.5, pulse=.5, time=1, travel=10)
        g.compose_preview(p, build_lut([(1, .5, .2)]))
        win = MainWindow("lyrics", True)
        win.resize(1920, 1080)
        win.set_track("Song", "Artist", "Album")
        win.lyrics.set_lyrics(Lyrics(times=[0.0, 3.0], lines=["Self test words", "next"]))
        win.lyrics.tick(1.0, True, 1.0)
        img = QImage(win.size(), QImage.Format_ARGB32_Premultiplied)
        win.render(img)
        win.set_view("albums")
        win.render(img)
        return f"interface font {font(14).family()!r}"
    step("views draw", views)
    with open(report, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + ("\nALL OK\n" if ok else "\nFAILED\n"))
    return 0 if ok else 1
