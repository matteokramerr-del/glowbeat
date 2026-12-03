"""What Glowbeat needs from Windows or macOS, behind one set of functions.

The rest of the app calls these and never checks the platform itself. Windows does it through
winutil (ctypes); the Mac through `open`, `pmset` and a LaunchAgent.
"""
from __future__ import annotations

import os
import subprocess
import sys

from . import log, services, winutil

_log = log.get("system")

IS_WINDOWS = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
LAUNCH_AGENT = "com.glowbeat.app"


def media_watcher(follow, on_snapshot):
    """What's playing: Windows media controls, or the Mac's music app scripting and browser tabs."""
    if IS_MAC:
        from .mac_media import MacMediaWatcher
        return MacMediaWatcher(follow=follow, on_snapshot=on_snapshot)
    from .smtc import MediaWatcher
    return MediaWatcher(follow=follow, on_snapshot=on_snapshot)


def audio_engine(analyzer, device_name, target_exe, music_playing, service=lambda: "apple_music",
                 source_bundle=lambda: ""):
    """Hears the music: Windows audio loopback, or ScreenCaptureKit on a Mac."""
    if IS_MAC:
        from .mac_audio import MacAudioEngine
        return MacAudioEngine(analyzer, service=service, music_playing=music_playing, source_bundle=source_bundle)
    from .audio_capture import AudioEngine
    return AudioEngine(analyzer, device_name=device_name, target_exe=target_exe, music_playing=music_playing)


def output_devices() -> list[str]:
    if IS_MAC:
        return []     # the Mac listens to the music app itself, there's no device to pick
    from .audio_capture import list_loopback_devices
    return list_loopback_devices()


def _run(cmd: list[str]) -> bool:
    try:
        subprocess.Popen(cmd, close_fds=True)
        return True
    except OSError as e:
        _log.warning("could not run %s: %s", cmd[0], e)
        return False


def open_url(url: str) -> bool:
    if IS_MAC:
        return _run(["open", url])
    if IS_WINDOWS:
        try:
            os.startfile(url)
            return True
        except OSError as e:
            _log.warning("could not open %s: %s", url, e)
            return False
    return _run(["xdg-open", url])


def mac_app_installed(bundle: str) -> bool:
    if not IS_MAC or not bundle:
        return False
    try:
        r = subprocess.run(["mdfind", f"kMDItemCFBundleIdentifier == '{bundle}'"], capture_output=True,
                           text=True, timeout=5)
        return bool(r.stdout.strip())
    except Exception:
        return False


def open_service(key: str) -> bool:
    """Brings up the music service: its desktop app when there is one, else its web player."""
    svc = services.get(key)
    if svc.key == "any":
        return False
    if IS_WINDOWS and svc.win_open and not svc.web_only:
        try:
            os.startfile(svc.win_open)
            return True
        except OSError as e:
            _log.info("could not open the %s app (%s), opening its web player", svc.name, e)
    if IS_MAC and svc.mac_bundle and not svc.web_only and mac_app_installed(svc.mac_bundle):
        if _run(["open", "-b", svc.mac_bundle]):
            return True
    return bool(svc.url) and open_url(svc.url)


def on_battery() -> bool:
    if IS_MAC:
        try:
            r = subprocess.run(["pmset", "-g", "batt"], capture_output=True, text=True, timeout=3)
            return "Battery Power" in r.stdout
        except Exception:
            return False
    return winutil.on_battery()


def launch_command() -> str:
    if IS_MAC:
        return sys.executable    # Contents/MacOS/Glowbeat inside the app
    return winutil.launch_command()


def set_start_at_login(enabled: bool) -> bool:
    """Starts Glowbeat when you sign in: the Run key on Windows, a LaunchAgent on a Mac."""
    if not IS_MAC:
        return winutil.set_start_with_windows(enabled, winutil.launch_command())
    path = os.path.expanduser(f"~/Library/LaunchAgents/{LAUNCH_AGENT}.plist")
    try:
        if not enabled:
            if os.path.exists(path):
                os.remove(path)
            return True
        import plistlib
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            plistlib.dump({"Label": LAUNCH_AGENT, "ProgramArguments": [sys.executable], "RunAtLoad": True,
                           "ProcessType": "Interactive"}, f)
        return True
    except OSError as e:
        _log.warning("could not change start at login: %s", e)
        return False


def start_at_login_label() -> str:
    return "Start when you log in" if IS_MAC else "Start with Windows"
