"""Where Glowbeat keeps its settings, cache and log."""
import os
import sys
from pathlib import Path

from . import APP_NAME


def bundled() -> bool:
    """True when running as the installed Glowbeat.exe app (its own Python inside)."""
    return os.path.basename(sys.executable).lower() == "glowbeat.exe"


def data_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~\\AppData\\Local")
    elif sys.platform == "darwin":
        # the Mac's usual place; the tests point XDG_DATA_HOME somewhere temporary instead
        base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/Library/Application Support")
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    path = Path(base) / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def settings_file() -> Path:
    return data_dir() / "settings.json"


def lyrics_cache_file() -> Path:
    return data_dir() / "lyrics_cache.json"


def log_file() -> Path:
    return data_dir() / "glowbeat.log"
