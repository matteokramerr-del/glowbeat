"""What's playing on a Mac, for the music service you picked.

Apple Music (the Music app) and Spotify are read through their own AppleScript support, which gives
the song, the exact position and play controls. Every service also works in a browser tab: the page's
Media Session (what the browser shows in Control Center) is read with a little JavaScript, which
needs Allow JavaScript from Apple Events turned on in Safari or Chrome. macOS asks once whether
Glowbeat may control each app.

Only apps that are already running are ever asked anything, so Glowbeat never opens one by itself.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import queue
import subprocess
import threading
import time

from . import log, services
from .smtc import MediaSnapshot
from .text import clean

_log = log.get("mac_media")

MUSIC = "com.apple.Music"
SPOTIFY = "com.spotify.client"
APP_PLAYERS = {MUSIC: "apple_music", SPOTIFY: "spotify"}
SAFARI = "com.apple.Safari"
# Chromium browsers all speak the same AppleScript as Chrome
CHROMIUM = ("com.google.Chrome", "com.microsoft.edgemac", "com.brave.Browser", "company.thebrowser.Browser",
            "com.vivaldi.Vivaldi")
BROWSERS = (SAFARI,) + CHROMIUM
SEP = "\x1e"      # between tabs in a browser answer
JS_OFF = "javascript from apple events"


# ---------------------------------------------------------------------- AppleScript
def osascript(script: str, timeout: float = 4.0) -> tuple[bool, str]:
    """Runs AppleScript. Returns (worked, output or error text)."""
    try:
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    if r.returncode != 0:
        return False, (r.stderr or "").strip()
    return True, (r.stdout or "").rstrip("\n")


def player_script(bundle: str) -> str:
    """The Music or Spotify state on one line: state, title, artist, album, length, position, extra."""
    extra = "artwork url of t" if bundle == SPOTIFY else "(database ID of t) as string"
    return f'''tell application id "{bundle}"
    set st to player state as string
    if st is "stopped" then return "stopped"
    set t to current track
    return st & tab & (name of t) & tab & (artist of t) & tab & (album of t) & tab & ((duration of t) as string) & tab & ((player position) as string) & tab & ({extra})
end tell'''


def _num(s: str) -> float | None:
    try:
        return float((s or "").strip().replace(",", "."))   # some regions write 183,5
    except ValueError:
        return None


def parse_player(bundle: str, out: str) -> dict | None:
    """The player_script answer as a dict, or None when nothing is loaded."""
    parts = out.split("\t")
    if len(parts) < 6 or parts[0] not in ("playing", "paused"):
        return None
    dur = _num(parts[4])
    if dur is not None and bundle == SPOTIFY:
        dur /= 1000.0           # Spotify gives milliseconds
    return {"playing": parts[0] == "playing", "title": clean(parts[1]), "artist": clean(parts[2]),
            "album": clean(parts[3]), "duration": dur, "position": _num(parts[5]),
            "extra": parts[6].strip() if len(parts) > 6 else ""}


def player_command(bundle: str, cmd: str) -> str:
    verb = {"playpause": "playpause", "next": "next track", "prev": "previous track", "play": "play",
            "pause": "pause"}.get(cmd)
    return f'tell application id "{bundle}" to {verb}' if verb else ""


# ---------------------------------------------------------------------- browser tabs
# single quotes only and no backslashes, so it sits inside an AppleScript string as it is
READ_JS = ("(function(){try{var ms=navigator.mediaSession;var m=ms&&ms.metadata;var e=null;"
           "var els=document.querySelectorAll('video,audio');for(var i=0;i<els.length;i++){if(!els[i].paused)"
           "{e=els[i];break}}if(!e&&els.length){e=els[0]}var art='';if(m&&m.artwork&&m.artwork.length)"
           "{art=m.artwork[m.artwork.length-1].src}return JSON.stringify({t:m?m.title:'',a:m?m.artist:'',"
           "al:m?m.album:'',art:art,st:ms?ms.playbackState:'',pos:e?e.currentTime:null,"
           "dur:e?e.duration:null,paused:e?e.paused:null})}catch(x){return JSON.stringify({err:String(x)})}})()")

_NEXT = "['next','next track','next song','skip forward','skip to next','next-button','skip-forward','skipcontrol__next']"
_PREV = ("['previous','previous track','previous song','skip back','skip to previous','previous-button',"
         "'skip-back','skipcontrol__previous']")


def control_js(cmd: str) -> str:
    """Clicks the page's own button (YouTube Music, Spotify, SoundCloud, TIDAL, Deezer, Amazon all label theirs)."""
    if cmd in ("playpause", "play", "pause"):
        return ("(function(){var els=document.querySelectorAll('video,audio');var e=null;for(var i=0;i<els.length;i++)"
                "{if(!els[i].paused){e=els[i];break}}if(!e&&els.length){e=els[0]}if(!e){return 'none'}"
                f"var want='{cmd}';if(want=='play'||(want=='playpause'&&e.paused)){{e.play()}}else{{e.pause()}}"
                "return 'ok'})()")
    words = _NEXT if cmd == "next" else _PREV
    return ("(function(){var words=" + words + ";var bs=document.querySelectorAll('button,[role=button],"
            "tp-yt-paper-icon-button,[data-testid],[class*=next],[class*=previous],[class*=skipControl]');"
            "for(var i=0;i<bs.length;i++){var b=bs[i];var l=((b.getAttribute('aria-label')||'')+'|'+"
            "(b.getAttribute('title')||'')+'|'+(b.getAttribute('data-testid')||'')+'|'+(b.className||'')).toLowerCase();"
            "var parts=l.split('|');for(var j=0;j<words.length;j++){for(var k=0;k<parts.length;k++){"
            "if(parts[k]==words[j]||parts[k].indexOf(words[j])>=0&&words[j].length>6){b.click();return 'ok'}}}}"
            "return 'none'})()")


def browser_script(bundle: str, hosts: list[str], js: str, first_only: bool = False) -> str:
    """Runs js in every tab whose address has one of hosts. Answers 'url<newline>result' per tab, SEP between."""
    cond = " or ".join(f'u contains "{h}"' for h in hosts) or "false"
    run = f'do JavaScript "{js}" in t' if bundle == SAFARI else f'execute t javascript "{js}"'
    tabs = "tabs of w"
    stop = "return out" if first_only else ""
    return f'''set out to ""
tell application id "{bundle}"
    repeat with w in windows
        repeat with t in {tabs}
            set u to URL of t
            if {cond} then
                set r to {run}
                set out to out & u & linefeed & r & "{SEP}"
                {stop}
            end if
        end repeat
    end repeat
end tell
return out'''


def parse_browser(out: str) -> list[dict]:
    """Tabs with a song in their Media Session, playing ones first."""
    tabs = []
    for chunk in out.split(SEP):
        if "\n" not in chunk:
            continue
        url, _, raw = chunk.partition("\n")
        try:
            d = json.loads(raw.strip() or "{}")
        except ValueError:
            continue
        if not isinstance(d, dict) or not d.get("t"):
            continue
        playing = d.get("paused") is False or d.get("st") == "playing"
        dur = d.get("dur")
        tabs.append({"url": url.strip(), "title": clean(d.get("t") or ""), "artist": clean(d.get("a") or ""),
                     "album": clean(d.get("al") or ""), "art": d.get("art") or "", "playing": playing,
                     "position": d.get("pos") if isinstance(d.get("pos"), (int, float)) else None,
                     "duration": dur if isinstance(dur, (int, float)) and dur == dur and 0 < dur < 36000 else None})
    tabs.sort(key=lambda t: not t["playing"])
    return tabs


def web_hosts(key: str) -> list[str]:
    if key == "any":
        return [h for s in services.SERVICES for h in s.web_hosts]
    return list(services.get(key).web_hosts)


# ---------------------------------------------------------------------- the watcher
def running_bundles() -> set[str]:
    try:
        from AppKit import NSWorkspace
        return {str(a.bundleIdentifier()) for a in NSWorkspace.sharedWorkspace().runningApplications()
                if a.bundleIdentifier()}
    except Exception:
        ok, out = osascript('tell application "System Events" to get bundle identifier of every process')
        return {b.strip() for b in out.split(",")} if ok else set()


class MacMediaWatcher:
    POLL = 0.5

    def __init__(self, follow=lambda: "apple_music", on_snapshot=lambda snap: None):
        self.follow = follow
        self.on_snapshot = on_snapshot
        self.commands: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.error = ""
        self.hint = ""                  # shown in the window when Glowbeat can't read the music
        self.available = True
        self.current_bundle = ""        # the app playing the music, for listening to its sound
        self._source = None             # ("app", bundle) or ("tab", browser bundle)
        self._art_key = None
        self._art: bytes | None = None
        self._art_hash = ""
        self._logged = set()

    def send(self, cmd: str) -> None:
        self.commands.put(cmd)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="media", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _note(self, msg: str) -> None:
        if msg not in self._logged:
            self._logged.add(msg)
            _log.info("%s", msg)

    # -- reading --------------------------------------------------------
    def _read_app(self, bundle: str) -> dict | None:
        ok, out = osascript(player_script(bundle))
        if not ok:
            if "-1743" in out or "not allowed" in out.lower():
                self.hint = ("Allow Glowbeat to control " + ("Music" if bundle == MUSIC else "Spotify")
                             + " in System Settings, Privacy and Security, Automation.")
            self._note(f"reading {bundle} failed: {out[:200]}")
            return None
        return parse_player(bundle, out)

    def _read_tabs(self, key: str, running: set[str]) -> tuple[str, dict] | None:
        hosts = web_hosts(key)
        if not hosts:
            return None
        best = None
        for b in BROWSERS:
            if b not in running:
                continue
            ok, out = osascript(browser_script(b, hosts, READ_JS), timeout=5.0)
            if not ok:
                if JS_OFF in out.lower():
                    where = "Safari's Develop menu" if b == SAFARI else "the browser's View, Developer menu"
                    self.hint = f"Turn on Allow JavaScript from Apple Events in {where} so Glowbeat can read the song."
                self._note(f"reading tabs in {b} failed: {out[:200]}")
                continue
            tabs = parse_browser(out)
            if tabs and (best is None or (tabs[0]["playing"] and not best[1]["playing"])):
                best = (b, tabs[0])
        return best

    def _pick(self) -> tuple[tuple, dict] | None:
        """((kind, bundle), info) for the music to follow right now."""
        key = self.follow()
        running = running_bundles()
        found = []
        for bundle, svc in APP_PLAYERS.items():
            if (key in (svc, "any")) and bundle in running:
                info = self._read_app(bundle)
                if info:
                    found.append((("app", bundle), info))
        svc = services.get(key)
        if key == "any" or not (svc.mac_app and found):
            tab = self._read_tabs(key, running)
            if tab:
                found.append((("tab", tab[0]), tab[1]))
        if not found:
            return None
        found.sort(key=lambda x: not x[1]["playing"])
        return found[0]

    def _art_for(self, source, info) -> None:
        key = (source, info["title"], info["artist"])
        if key == self._art_key:
            return
        self._art_key, self._art = key, None
        data = None
        try:
            if source == ("app", MUSIC):
                data = self._music_artwork()
            elif info.get("extra" if source[0] == "app" else "art"):
                from . import net
                url = info.get("extra") if source[0] == "app" else info.get("art")
                if url and url.startswith("http"):
                    data = net.get_bytes(url, timeout=6.0)
        except Exception as e:
            _log.debug("artwork read failed: %s", e)
        if data:
            self._art = data
            self._art_hash = hashlib.sha1(data).hexdigest()

    def _music_artwork(self) -> bytes | None:
        """The Music app's own artwork, written to a file by AppleScript (raw data can't pass through stdout)."""
        from .paths import data_dir
        path = str(data_dir() / "music_artwork.bin")
        script = f'''tell application id "{MUSIC}"
    if (count of artworks of current track) is 0 then return "none"
    set d to raw data of artwork 1 of current track
end tell
set f to open for access (POSIX file "{path}") with write permission
set eof f to 0
write d to f
close access f
return "ok"'''
        ok, out = osascript(script, timeout=6.0)
        if not ok or out != "ok":
            return None
        try:
            with open(path, "rb") as fh:
                return fh.read()
        finally:
            try:
                os.remove(path)
            except OSError:
                pass

    # -- controls -------------------------------------------------------
    def _run_command(self, cmd: str) -> None:
        src = self._source
        if src is None:
            return
        steps = [cmd]
        if cmd.startswith(("skip:", "back:")):
            n = max(0, min(30, int(cmd.split(":")[1])))
            steps = ["next" if cmd.startswith("skip:") else "prev"] * n
        for k, c in enumerate(steps):
            if src[0] == "app":
                script = player_command(src[1], c)
            else:
                script = browser_script(src[1], web_hosts(self.follow()), control_js(c), first_only=True)
            if script:
                ok, out = osascript(script)
                if not ok:
                    _log.info("media command %s failed: %s", c, out[:200])
            if k < len(steps) - 1:
                time.sleep(0.4)

    # -- the loop -------------------------------------------------------
    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                while True:
                    try:
                        self._run_command(self.commands.get_nowait())
                    except queue.Empty:
                        break
                t0 = time.monotonic()
                picked = self._pick()
                snap = MediaSnapshot()
                if picked is None:
                    self._source = None
                    self.current_bundle = ""
                else:
                    source, info = picked
                    self._source = source
                    self.current_bundle = source[1]
                    self.hint = ""
                    snap.app_id = f"mac:{source[1]}"
                    snap.is_apple_music = source == ("app", MUSIC)
                    snap.title, snap.artist, snap.album = info["title"], info["artist"], info["album"]
                    snap.playing = info["playing"]
                    snap.duration = info.get("duration")
                    if info.get("position") is not None:
                        # stamped halfway through the read, which is when the position was most likely taken
                        snap.timeline_position = float(info["position"])
                        snap.timeline_updated = (_dt.datetime.now(_dt.timezone.utc)
                                                 - _dt.timedelta(seconds=(time.monotonic() - t0) / 2))
                    self._art_for(source, info)
                    snap.art = self._art
                    snap.art_hash = self._art_hash if self._art else ""
                self.error = ""
                self.on_snapshot(snap)
            except Exception as e:
                self.error = str(e)
                _log.warning("media watcher problem: %s", e)
                self._stop.wait(2.0)
                continue
            try:
                cmd = self.commands.get(timeout=self.POLL)
                self.commands.put(cmd)
            except queue.Empty:
                pass
