"""User settings, saved as JSON."""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field, fields

from . import log
from .paths import settings_file

_log = log.get("settings")

STYLES = ["rim", "halo", "glow", "neon", "pulse", "waves", "aurora"]
STYLE_LABELS = {
    "rim": "Light strip",
    "halo": "Halo",
    "glow": "Soft glow",
    "neon": "Neon line",
    "pulse": "Bass pulse",
    "waves": "Waves",
    "aurora": "Aurora",
}
PLACEMENTS = ["all", "bottom", "top", "sides", "corners"]
PLACEMENT_LABELS = {
    "all": "All edges",
    "bottom": "Bottom",
    "top": "Top",
    "sides": "Sides",
    "corners": "Corners",
}
from .services import KEYS as SERVICE_KEYS
WALLPAPER_STYLES = ["living", "cover"]
VIEWS = ["albums", "lyrics"]             # what the big area of the window shows


@dataclass
class Settings:
    # the Glowbeat window fills this monitor ("" means the Windows main monitor)
    main_screen: str = ""

    # the window
    view: str = "albums"                 # albums | lyrics, picked on the Now Playing panel
    queue_shown: bool = True             # the Up Next and History panel on the left

    # edge light, along the window's edges
    light_enabled: bool = True
    style: str = "rim"
    placement: str = "all"
    thickness: int = 56
    brightness: int = 95
    beat_reaction: int = 75
    drift_speed: int = 40
    use_album_colors: bool = True
    custom_color: str = "#7c5cff"

    # lyrics (the Focus look)
    lyrics_size: int = 40
    lyrics_offset_ms: int = 0
    song_offsets_ms: dict = field(default_factory=dict)

    # moving wallpaper, the window's background
    wallpaper_enabled: bool = True
    wallpaper_style: str = "living"
    wallpaper_motion: int = 60

    # stickers: [{"id", "src", "screen", "x", "y", "scale", "cutout"}]
    stickers: list = field(default_factory=list)

    # general
    tray_pulse: bool = True
    follow: str = "apple_music"           # the music service Glowbeat follows (see services.py)
    service_chosen: bool = False          # picked on first start, so a new person is asked once
    audio_device: str = ""
    optimized: bool = False
    start_with_windows: bool = False
    look_version: int = 6                 # bumps when a new default look should reach people upgrading

    def clamp(self) -> "Settings":
        def pick(v, allowed, default):
            return v if v in allowed else default
        self.style = pick(self.style, STYLES, "rim")
        self.view = pick(self.view, VIEWS, "albums")
        self.queue_shown = bool(self.queue_shown)
        self.placement = pick(self.placement, PLACEMENTS, "all")
        self.follow = pick(self.follow, SERVICE_KEYS, "apple_music")
        self.service_chosen = bool(self.service_chosen)
        self.wallpaper_style = pick(self.wallpaper_style, WALLPAPER_STYLES, "living")
        self.thickness = int(min(200, max(16, int(self.thickness))))
        self.brightness = int(min(100, max(10, int(self.brightness))))
        self.beat_reaction = int(min(100, max(0, int(self.beat_reaction))))
        self.drift_speed = int(min(100, max(0, int(self.drift_speed))))
        self.lyrics_size = int(min(90, max(18, int(self.lyrics_size))))
        self.lyrics_offset_ms = int(min(10000, max(-10000, int(self.lyrics_offset_ms))))
        self.wallpaper_motion = int(min(100, max(0, int(self.wallpaper_motion))))
        if not isinstance(self.stickers, list):
            self.stickers = []
        if not isinstance(self.song_offsets_ms, dict):
            self.song_offsets_ms = {}
        for name in ("main_screen", "custom_color", "audio_device"):
            if not isinstance(getattr(self, name), str):
                setattr(self, name, "")
        if not self.custom_color:
            self.custom_color = "#7c5cff"
        if len(self.song_offsets_ms) > 500:
            keys = list(self.song_offsets_ms.keys())[-500:]
            self.song_offsets_ms = {k: self.song_offsets_ms[k] for k in keys}
        self.stickers = [s for s in self.stickers if isinstance(s, dict) and s.get("src")][:40]
        return self

    @classmethod
    def load(cls) -> "Settings":
        path = settings_file()
        s = cls()
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            known = {f.name for f in fields(cls)}
            # settings from version 1
            if "disabled_screens" in data and "light_screens" not in data and data["disabled_screens"]:
                data["light_screens"] = "all"
            if data.get("style") == "glow" and "light_screens" not in data:
                data["style"] = "halo"   # new default look for people upgrading
            if int(data.get("look_version", 0) or 0) < 3:
                # the 2.1 look: light strip, stage lyrics in the middle of the screen
                data["style"] = "rim"
                data["thickness"] = 56
                data["brightness"] = max(85, int(data.get("brightness", 95) or 95))
                data["lyrics_style"] = "stage"
                data["lyrics_position"] = "center"
                data["look_version"] = 3
            if int(data.get("look_version", 0) or 0) < 4:
                # the 2.4 look: Focus lyrics, after Apple Music
                data["lyrics_style"] = "lines"
                # Focus shows several lines at once, so a size picked for Stage's single words runs too big
                data["lyrics_size"] = min(int(data.get("lyrics_size", 40) or 40), 52)
                data["look_version"] = 4
            if int(data.get("look_version", 0) or 0) < 5:
                # the full screen window: the queue keeps the desktop player's choice, and the
                # window goes where the player was when that monitor was picked on its own.
                if "queue_shown" not in data and "player_queue" in data:
                    data["queue_shown"] = bool(data["player_queue"])
                if not data.get("main_screen") and data.get("player_screen"):
                    data["main_screen"] = data["player_screen"]
                data["look_version"] = 5
            if int(data.get("look_version", 0) or 0) < 6:
                # the service picker: someone upgrading already uses Glowbeat with their app, so don't ask
                data.setdefault("service_chosen", True)
                data["look_version"] = 6
            for k, v in data.items():
                if k in known:
                    setattr(s, k, v)
        except FileNotFoundError:
            pass
        except Exception as e:  # corrupt file: start fresh but keep a copy
            _log.warning("Could not read settings (%s), using defaults", e)
            try:
                os.replace(path, str(path) + ".bad")
            except OSError:
                pass
        try:
            return s.clamp()
        except Exception as e:
            _log.warning("Settings had bad values (%s), using defaults", e)
            return cls()

    def save(self) -> None:
        path = settings_file()
        try:
            fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix="settings", suffix=".tmp")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(asdict(self), f, indent=2)
            os.replace(tmp, path)
        except Exception as e:
            _log.warning("Could not save settings: %s", e)
