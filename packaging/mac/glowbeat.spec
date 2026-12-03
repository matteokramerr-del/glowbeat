# PyInstaller recipe for Glowbeat.app. Run by build_mac.sh on a Mac (or GitHub's Mac machines).
import os
import re
import sys

from PyInstaller.utils.hooks import collect_data_files

ROOT = os.path.abspath(os.path.join(SPECPATH, "..", ".."))
sys.path.insert(0, ROOT)
with open(os.path.join(ROOT, "glowbeat", "__init__.py"), encoding="utf-8") as f:
    VERSION = re.search(r'APP_VERSION = "([^"]+)"', f.read()).group(1)

a = Analysis(
    [os.path.join(SPECPATH, "launch.py")],
    pathex=[ROOT],
    datas=collect_data_files("glowbeat") + [(os.path.join(ROOT, "glowbeat.ico"), ".")],
    hiddenimports=["glowbeat.mac_media", "glowbeat.mac_audio", "PySide6.QtNetwork",
                   "AppKit", "Foundation", "Quartz", "CoreMedia", "ScreenCaptureKit", "objc"],
    excludes=["comtypes", "pyaudiowpatch", "winrt", "tkinter", "PySide6.QtWebEngineCore", "PySide6.Qt3DCore"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Glowbeat", console=False,
          argv_emulation=False, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="Glowbeat", upx=False)
app = BUNDLE(
    coll,
    name="Glowbeat.app",
    icon=os.path.join(SPECPATH, "glowbeat.icns"),
    bundle_identifier="com.glowbeat.app",
    version=VERSION,
    info_plist={
        "CFBundleName": "Glowbeat",
        "CFBundleDisplayName": "Glowbeat",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "LSMinimumSystemVersion": "13.0",
        "NSHighResolutionCapable": True,
        "LSApplicationCategoryType": "public.app-category.music",
        # shown when macOS asks whether Glowbeat may read and control your music app
        "NSAppleEventsUsageDescription": "Glowbeat reads the song playing in your music app and its play, "
                                         "pause and skip buttons.",
        "NSScreenCaptureUsageDescription": "Glowbeat listens to your music app's sound to follow the beat. "
                                           "It never records your screen.",
    },
)
