"""The music services Glowbeat can follow, and how each one shows up on Windows and on a Mac.

Windows: every service reports to the Windows media controls. Desktop apps report under their own
id. Web players (YouTube Music, SoundCloud, any service in a browser tab) report under the browser.
Mac: Apple Music and Spotify are read through their own scripting. Every service also works in a
browser tab, read through the page's Media Session (the same info the browser shows in Control Center).
"""
from __future__ import annotations

from dataclasses import dataclass

BROWSER_IDS = ("chrome", "msedge", "firefox", "opera", "brave", "vivaldi", "arc", "safari")


@dataclass(frozen=True)
class Service:
    key: str
    name: str
    win_ids: tuple = ()          # pieces of the Windows media session id of its desktop app
    win_exes: tuple = ()         # its desktop app's program, for listening to its sound
    web_hosts: tuple = ()        # its web player, for finding the browser tab
    url: str = ""                # its web player, opened when the desktop app isn't there
    win_open: str = ""           # how Windows opens the desktop app
    mac_app: str = ""            # the Mac app with scripting Glowbeat can read ("" when it has none)
    mac_bundle: str = ""         # the Mac app's bundle id, for opening it and listening to its sound
    web_only: bool = False       # no desktop app: always a browser tab

    def matches_app_id(self, app_id: str) -> bool:
        """True when a Windows media session belongs to this service (its app, or a browser for the web player)."""
        a = (app_id or "").lower()
        if not a:
            return False
        if any(k in a for k in self.win_ids):
            return True
        return bool(self.web_hosts) and any(b in a for b in BROWSER_IDS)

    def matches_url(self, url: str) -> bool:
        u = (url or "").lower()
        return any(h in u for h in self.web_hosts)


SERVICES: list[Service] = [
    Service("apple_music", "Apple Music", win_ids=("applemusic", "itunes"), win_exes=("applemusic.exe",),
            web_hosts=("music.apple.com",), url="https://music.apple.com",
            win_open="shell:AppsFolder\\AppleInc.AppleMusicWin_nzyj5cx40ttqa!App",
            mac_app="Music", mac_bundle="com.apple.Music"),
    Service("spotify", "Spotify", win_ids=("spotify",), win_exes=("spotify.exe",),
            web_hosts=("open.spotify.com",), url="https://open.spotify.com",
            win_open="spotify:", mac_app="Spotify", mac_bundle="com.spotify.client"),
    Service("youtube_music", "YouTube Music", win_ids=("music.youtube", "cinhimbnkkaeohfgghhklpknlkffjgod"),
            web_hosts=("music.youtube.com",), url="https://music.youtube.com", web_only=True),
    Service("amazon_music", "Amazon Music", win_ids=("amazon",), win_exes=("amazon music.exe",),
            web_hosts=("music.amazon.",), url="https://music.amazon.com", mac_bundle="com.amazon.music"),
    Service("tidal", "TIDAL", win_ids=("tidal",), win_exes=("tidal.exe",),
            web_hosts=("listen.tidal.com", "tidal.com/browse"), url="https://listen.tidal.com",
            mac_bundle="com.tidal.desktop"),
    Service("deezer", "Deezer", win_ids=("deezer",), win_exes=("deezer.exe",),
            web_hosts=("deezer.com",), url="https://www.deezer.com", mac_bundle="com.deezer.deezer-desktop"),
    Service("soundcloud", "SoundCloud", win_ids=("soundcloud",),
            web_hosts=("soundcloud.com",), url="https://soundcloud.com", web_only=True),
    Service("any", "Any music app"),
]
BY_KEY = {s.key: s for s in SERVICES}
KEYS = [s.key for s in SERVICES]


def get(key: str) -> Service:
    return BY_KEY.get(key) or BY_KEY["apple_music"]


def for_app_id(app_id: str) -> Service | None:
    """The service a Windows media session id belongs to, judged by its desktop app id only."""
    a = (app_id or "").lower()
    for s in SERVICES:
        if s.win_ids and any(k in a for k in s.win_ids):
            return s
    return None


def is_browser_id(app_id: str) -> bool:
    a = (app_id or "").lower()
    return any(b in a for b in BROWSER_IDS)
