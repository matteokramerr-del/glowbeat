"""Reads the Apple Music for Windows window through UI Automation (the screen reader interface).

Windows media controls don't say where Apple Music is in the song, so for
lyric timing we read Apple Music's own progress bar. Nothing is clicked or
moved, and it works while Apple Music is minimised.
"""
from __future__ import annotations

import re
import sys
import threading
import time
from dataclasses import dataclass

from . import log
from .text import clean, split_apple_music_subtitle
from .winutil import IS_WINDOWS, window_title, windows_of_process

_log = log.get("am_ui")

UIA_AutomationIdPropertyId = 30011
UIA_ClassNamePropertyId = 30012
UIA_RangeValuePatternId = 10003
UIA_ControlTypePropertyId = 30003
UIA_NamePropertyId = 30005
CT_LIST, CT_LISTITEM, CT_TEXT, CT_DATAITEM, CT_TREE, CT_TREEITEM = 50008, 50007, 50020, 50029, 50023, 50024
QUEUE_HINTS = ("queue", "playingnext", "upnext", "playnext", "nextup")
HISTORY_HINTS = ("history", "recentlyplayed", "previouslyplayed")
CT_BUTTON = 50000
UIA_InvokePatternId, UIA_SelectionItemPatternId, UIA_TogglePatternId = 10000, 10010, 10015
UIA_LegacyIAccessiblePatternId = 10018
TreeScope_Children = 2
TreeScope_Descendants = 4
_TIME = re.compile(r"^-?(\d{1,3}):(\d{2})$")


QUEUE_BUTTON_ID = "PlayQueueToggleButton"   # the Queue button at the top right, a ToggleButton
QUEUE_LIST_ID = "PlayQueueListView"         # the one list in the Queue panel, for both of its tabs
TAB_NEXT, TAB_HISTORY = "Playing Next", "History"   # the panel's two tabs, ToggleButtons


def list_kind(context: str) -> str:
    """Which Apple Music list this is, from its name and its parents' names.
    "next" for Playing Next, "history" for its History view, "" for anything else (pages you browse)."""
    flat = context.lower().replace(" ", "")
    if any(h in flat for h in HISTORY_HINTS):
        return "history"
    if any(h in flat for h in QUEUE_HINTS):
        return "next"
    return ""


def panel_list_kind(context: str, history_tab_on: bool) -> str:
    """list_kind, knowing which tab the Queue panel shows. Its History tab reuses the same
    PlayQueueListView, so the list's own name can't tell the two apart."""
    kind = list_kind(context)
    if kind == "next" and history_tab_on and QUEUE_LIST_ID.lower() in context.lower():
        return "history"
    return kind


@dataclass
class AMReading:
    title: str = ""
    subtitle: str = ""
    artist: str = ""
    album: str = ""
    paused: bool | None = None      # None when the button label isn't English
    value: float | None = None      # progress bar value
    maximum: float | None = None
    current_s: int | None = None    # from the time label, when visible
    remaining_s: int | None = None
    mini_player: bool = False
    at: float = 0.0                 # monotonic time the progress bar was read
    at_label: float = 0.0           # monotonic time the time label was read


def parse_time(s: str | None) -> int | None:
    m = _TIME.match((s or "").strip())
    if not m:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


def dedupe_marquee(s: str) -> str:
    """The Mini Player repeats scrolling text (abcabc). Return one copy."""
    s = s or ""
    n = len(s)
    for k in range(2, 9):
        if n % k == 0:
            part = s[: n // k]
            if part * k == s and part.strip():
                return dedupe_marquee(part)
    # repeated with a separator gap, e.g. "abc   abc   "
    half = (n + 1) // 2
    if n > 3 and s[:half - 1].strip() and s[:half - 1].strip() == s[half:].strip():
        return s[:half - 1].strip()
    return s


class AppleMusicUI:
    PERIOD = 0.25
    IDLE_PERIOD = 3.0

    QUEUE_PERIOD = 6.0

    def __init__(self, on_reading=lambda r: None, enabled=lambda: True,
                 on_queue=lambda rows, note: None, want_queue=lambda: False):
        self.on_reading = on_reading
        self.enabled = enabled
        self.on_queue = on_queue
        self.want_queue = want_queue
        self._queue_at = 0.0
        self._queue_note = None
        self._dump_at = 0.0
        self.queue_poke = threading.Event()
        self._requests: list = []          # ("play", title, index, done) or ("open", done), run on the reader thread
        self._req_lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.error = ""
        self.found = False
        self._cache = None

    def start(self) -> None:
        if not IS_WINDOWS:
            return
        self._thread = threading.Thread(target=self._run, name="am_ui", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    # ------------------------------------------------------------------
    def _init_uia(self):
        if "comtypes" not in sys.modules:
            sys.coinit_flags = 0  # multithreaded apartment for this thread
        import comtypes
        import comtypes.client
        try:
            comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        except OSError:
            pass
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as UIA
        self.UIA = UIA
        self.uia = comtypes.CoCreateInstance(UIA.CUIAutomation._reg_clsid_, interface=UIA.IUIAutomation,
                                             clsctx=comtypes.CLSCTX_INPROC_SERVER)

    def _cond(self, prop, value):
        return self.uia.CreatePropertyCondition(prop, value)

    def _find(self):
        """Locate the controls once; reading them later is cheap."""
        hwnds = windows_of_process("applemusic.exe")
        if not hwnds:
            return None
        main = None
        for hwnd in hwnds:
            name = window_title(hwnd).replace(" ", "")
            el = self.uia.ElementFromHandle(hwnd)
            if not el:
                continue
            if name == "MiniPlayer":
                panel = el.FindFirst(TreeScope_Descendants, self._cond(UIA_ClassNamePropertyId, "InputSiteWindowClass"))
                if panel:
                    return self._collect(panel, panel, mini=True)
            elif main is None:
                transport = el.FindFirst(TreeScope_Descendants, self._cond(UIA_AutomationIdPropertyId, "TransportBar"))
                if transport:
                    lcd = transport.FindFirst(TreeScope_Children, self._cond(UIA_AutomationIdPropertyId, "LCD"))
                    if lcd:
                        main = self._collect(transport, lcd, mini=False)
        return main

    def _collect(self, panel, fields_parent, mini: bool) -> dict:
        c = {"panel": panel, "fields_parent": fields_parent, "mini": mini}
        c["play"] = panel.FindFirst(TreeScope_Children, self._cond(UIA_AutomationIdPropertyId, "TransportControl_PlayPauseStop"))
        scrub_id = "Scrubber" if mini else "LCDScrubber"
        scrub = fields_parent.FindFirst(TreeScope_Children, self._cond(UIA_AutomationIdPropertyId, scrub_id))
        c["range"] = None
        if scrub:
            try:
                pat = scrub.GetCurrentPattern(UIA_RangeValuePatternId)
                if pat:
                    c["range"] = pat.QueryInterface(self.UIA.IUIAutomationRangeValuePattern)
            except Exception:
                c["range"] = None
        c["found_at"] = time.monotonic()
        return c

    def _read(self, c) -> AMReading:
        r = AMReading(mini_player=c["mini"], at=time.monotonic())
        fp = c["fields_parent"]
        arr = fp.FindAll(TreeScope_Children, self._cond(UIA_AutomationIdPropertyId, "myScrollViewer"))
        els = [arr.GetElement(i) for i in range(arr.Length)] if arr else []
        if len(els) >= 2:
            a, b = els[0], els[1]
            # the song name sits above the artist line
            if a.CurrentBoundingRectangle.bottom > b.CurrentBoundingRectangle.bottom:
                a, b = b, a
            title, subtitle = a.CurrentName or "", b.CurrentName or ""
            if c["mini"]:
                title, subtitle = dedupe_marquee(title), dedupe_marquee(subtitle)
            r.title, r.subtitle = clean(title), clean(subtitle)
            r.artist, r.album = split_apple_music_subtitle(r.subtitle)
        play = c.get("play")
        if play:
            label = (play.CurrentName or "").strip()
            if label in ("Play", "Pause"):
                r.paused = label == "Play"
        rng = c.get("range")
        if rng:
            t0 = time.monotonic()
            r.value = float(rng.CurrentValue)
            r.at = (t0 + time.monotonic()) / 2   # stamp the moment the position was read
            r.maximum = float(rng.CurrentMaximum)
        cur = fp.FindFirst(TreeScope_Children, self._cond(UIA_AutomationIdPropertyId, "CurrentTime"))
        rem = fp.FindFirst(TreeScope_Children, self._cond(UIA_AutomationIdPropertyId, "Duration"))
        if cur and rem:
            t0 = time.monotonic()
            r.current_s = parse_time(cur.CurrentName)
            r.at_label = (t0 + time.monotonic()) / 2
            r.remaining_s = parse_time(rem.CurrentName)
        return r

    # -- Playing Next ----------------------------------------------------
    def _texts(self, el, limit: int = 4) -> list[str]:
        out = []
        try:
            arr = el.FindAll(TreeScope_Descendants, self._cond(UIA_ControlTypePropertyId, CT_TEXT))
            for i in range(min(arr.Length, 8)):
                t = clean(arr.GetElement(i).CurrentName or "")
                if t and t not in out:
                    out.append(t)
                if len(out) >= limit:
                    break
        except Exception:
            pass
        if not out:
            name = clean(el.CurrentName or "")
            if name:
                out = [name]
        return out

    def _context(self, el, depth: int = 8) -> str:
        """The element and its parents as one lowercase string, for spotting the Playing Next panel."""
        parts = []
        walker = self.uia.ControlViewWalker
        cur = el
        for _ in range(depth):
            try:
                parts.append(f"{cur.CurrentAutomationId or ''}/{cur.CurrentName or ''}/{cur.CurrentClassName or ''}")
                cur = walker.GetParentElement(cur)
            except Exception:
                break
            if not cur:
                break
        return " < ".join(parts)

    def _item_cond(self):
        return self.uia.CreateOrCondition(
            self.uia.CreateOrCondition(self._cond(UIA_ControlTypePropertyId, CT_LISTITEM),
                                       self._cond(UIA_ControlTypePropertyId, CT_DATAITEM)),
            self._cond(UIA_ControlTypePropertyId, CT_TREEITEM))

    def _main_windows(self):
        for hwnd in windows_of_process("applemusic.exe"):
            if window_title(hwnd).replace(" ", "") == "MiniPlayer":
                continue
            win = self.uia.ElementFromHandle(hwnd)
            if win:
                yield win

    def _toggle_state(self, el) -> int | None:
        """0 off, 1 on, None when it isn't a toggle."""
        try:
            pat = el.GetCurrentPattern(UIA_TogglePatternId)
            if pat:
                return int(pat.QueryInterface(self.UIA.IUIAutomationTogglePattern).CurrentToggleState)
        except Exception:
            pass
        return None

    def _tab(self, win, name: str):
        cond = self.uia.CreateAndCondition(self._cond(UIA_NamePropertyId, name),
                                           self._cond(UIA_ClassNamePropertyId, "ToggleButton"))
        return win.FindFirst(TreeScope_Descendants, cond)

    def _history_tab_on(self, win) -> bool:
        tab = self._tab(win, TAB_HISTORY)
        return bool(tab) and self._toggle_state(tab) == 1

    def _queue_lists(self):
        """(list element, context, kind) for every list in Apple Music, kind "next", "history" or ""."""
        cond = self.uia.CreateOrCondition(self._cond(UIA_ControlTypePropertyId, CT_LIST),
                                          self._cond(UIA_ControlTypePropertyId, CT_TREE))
        for win in self._main_windows():
            lists = win.FindAll(TreeScope_Descendants, cond)
            history_on = None
            for i in range(min(lists.Length, 40)):
                lst = lists.GetElement(i)
                ctx = self._context(lst)
                if history_on is None and QUEUE_LIST_ID.lower() in ctx.lower():
                    history_on = self._history_tab_on(win)
                yield lst, ctx, panel_list_kind(ctx, bool(history_on))

    def read_queue(self, current_title: str = "") -> tuple[list[list[str]] | None, str]:
        """Rows of Apple Music's Playing Next list as text. Read only.

        Only a list that sits in Apple Music's Playing Next panel counts. A page you happen to be
        browsing can contain the song that's playing, and that isn't your queue.
        """
        from .text import norm
        best, best_score, seen = None, -1, []
        for lst, ctx, kind in self._queue_lists():
            items = lst.FindAll(TreeScope_Children, self._item_cond())
            rows = [self._texts(items.GetElement(j)) for j in range(min(items.Length, 60))]
            rows = [r for r in rows if r]
            seen.append(f"[{kind or '-'}] {ctx[:90]} ({len(rows)})")
            if kind != "next" or not rows:
                continue
            has_current = bool(current_title) and any(norm(r[0]) == norm(current_title) for r in rows)
            score = 1 + 2 * has_current
            if score > best_score:
                best, best_score = rows, score
        note = "lists: " + " | ".join(seen[:10]) if seen else "no lists"
        return best, note

    def dump(self, path) -> None:
        """Write the parts of Apple Music's window that matter for Continue Playing to a text file."""
        lines = [time.strftime("%Y-%m-%d %H:%M:%S")]
        try:
            for lst, ctx, kind in self._queue_lists():
                items = lst.FindAll(TreeScope_Children, self._item_cond())
                lines.append(f"LIST kind={kind or '-'} rows={items.Length} :: {ctx}")
                for j in range(min(items.Length, 3)):
                    it = items.GetElement(j)
                    lines.append(f"    row {j}: {self._texts(it)} patterns={self._patterns(it)}")
            btn = self._cond(UIA_ControlTypePropertyId, CT_BUTTON)
            for win in self._main_windows():
                arr = win.FindAll(TreeScope_Descendants, btn)
                for i in range(min(arr.Length, 120)):
                    b = arr.GetElement(i)
                    name, aid = b.CurrentName or "", b.CurrentAutomationId or ""
                    if name or aid:
                        lines.append(f"BUTTON id={aid!r} name={name!r} class={b.CurrentClassName or ''!r}")
        except Exception as e:
            lines.append(f"failed: {e}")
        try:
            path.write_text("\n".join(lines), encoding="utf-8")
        except OSError:
            pass

    def _patterns(self, el) -> str:
        out = []
        for pid, name in ((UIA_InvokePatternId, "invoke"), (UIA_SelectionItemPatternId, "select"),
                          (UIA_TogglePatternId, "toggle"), (UIA_LegacyIAccessiblePatternId, "legacy")):
            try:
                if el.GetCurrentPattern(pid):
                    out.append(name)
            except Exception:
                pass
        return ",".join(out)

    # -- acting on Apple Music when you click in Continue Playing ----------
    def request_play(self, title: str, index: int, done) -> None:
        with self._req_lock:
            self._requests.append(("play", title, index, done))
        self._wake.set()

    def request_open_queue(self, done=lambda ok, how: None) -> None:
        with self._req_lock:
            self._requests.append(("open", done))
        self._wake.set()

    def _press(self, el) -> str:
        """Press a control the way a screen reader would. Returns how, or "" if it can't be pressed."""
        for pid, iface, call, how in ((UIA_InvokePatternId, "IUIAutomationInvokePattern", "Invoke", "invoke"),
                                      (UIA_TogglePatternId, "IUIAutomationTogglePattern", "Toggle", "toggle"),
                                      (UIA_LegacyIAccessiblePatternId, "IUIAutomationLegacyIAccessiblePattern",
                                       "DoDefaultAction", "default action")):
            try:
                pat = el.GetCurrentPattern(pid)
                if pat:
                    getattr(pat.QueryInterface(getattr(self.UIA, iface)), call)()
                    return how
            except Exception:
                continue
        return ""

    def _do_play(self, title: str, index: int) -> tuple[bool, str]:
        from .text import norm
        for lst, ctx, kind in self._queue_lists():
            if kind != "next":
                continue
            items = lst.FindAll(TreeScope_Children, self._item_cond())
            matches = [j for j in range(min(items.Length, 60)) if norm((self._texts(items.GetElement(j)) or [""])[0]) == norm(title)]
            if not matches:
                continue
            j = min(matches, key=lambda k: abs(k - index))
            row = items.GetElement(j)
            # a play button inside the row first, then the row itself
            how = ""
            btns = row.FindAll(TreeScope_Descendants, self._cond(UIA_ControlTypePropertyId, CT_BUTTON))
            for k in range(btns.Length):
                b = btns.GetElement(k)
                if "play" in (b.CurrentName or "").lower() or "play" in (b.CurrentAutomationId or "").lower():
                    how = self._press(b)
                    if how:
                        how = f"play button in row ({how})"
                        break
            if not how:
                how = self._press(row)
                how = how and f"row ({how})"
            if not how:
                return False, f"row found, patterns={self._patterns(row)}"
            # Apple Music accepts a row's "Double Click" default action and then does nothing,
            # so a press only counts once that song is really playing
            if self._now_playing_becomes(title):
                return True, how
            return False, f"{how} pressed, but Apple Music didn't play it"
        return False, "no Playing Next list"

    def _now_playing_becomes(self, title: str, wait: float = 2.5) -> bool:
        from .text import norm
        end = time.monotonic() + wait
        while time.monotonic() < end:
            time.sleep(0.25)
            try:
                self._cache = None
                r = self.read_once()
            except Exception:
                continue
            if r is not None and norm(r.title) == norm(title):
                return True
        return False

    def _do_open(self) -> tuple[bool, str]:
        """Open the Queue panel on its Playing Next tab. Never presses a toggle that is already on,
        because pressing the Queue button again closes the panel."""
        for win in self._main_windows():
            btn = win.FindFirst(TreeScope_Descendants, self._cond(UIA_AutomationIdPropertyId, QUEUE_BUTTON_ID))
            if not btn:
                continue
            state = self._toggle_state(btn)
            if state == 1:
                said = "Queue already open"
            else:
                how = self._press(btn)
                if not how:
                    return False, f"{QUEUE_BUTTON_ID} (not pressable)"
                said = f"{QUEUE_BUTTON_ID} ({how}, was {'off' if state == 0 else 'unknown'})"
                time.sleep(0.6)    # the panel slides in
            if self._history_tab_on(win):
                tab = self._tab(win, TAB_NEXT)
                if tab and self._toggle_state(tab) != 1 and self._press(tab):
                    said += ", switched from History to Playing Next"
            return True, said
        # an Apple Music without that button id: fall back to the label, still minding the toggle
        btn = self._cond(UIA_ControlTypePropertyId, CT_BUTTON)
        for win in self._main_windows():
            arr = win.FindAll(TreeScope_Descendants, btn)
            for i in range(min(arr.Length, 200)):
                b = arr.GetElement(i)
                label = f"{b.CurrentAutomationId or ''} {b.CurrentName or ''}".lower().replace(" ", "")
                if any(h in label for h in QUEUE_HINTS):
                    if self._toggle_state(b) == 1:
                        return True, f"{b.CurrentName or b.CurrentAutomationId} already open"
                    how = self._press(b)
                    return bool(how), f"{b.CurrentName or b.CurrentAutomationId} ({how or 'not pressable'})"
        return False, "no Playing Next button"

    def _handle_requests(self) -> None:
        with self._req_lock:
            reqs, self._requests = self._requests, []
        for req in reqs:
            try:
                if req[0] == "play":
                    ok, how = self._do_play(req[1], req[2])
                    req[3](ok, how)
                elif req[0] == "open":
                    ok, how = self._do_open()
                    req[1](ok, how)
                    self._queue_at = 0.0     # read the list once the panel opens
            except Exception as e:
                _log.info("Apple Music request failed: %s", e)
                try:
                    (req[3] if req[0] == "play" else req[1])(False, str(e))
                except Exception:
                    pass

    def _maybe_queue(self, title: str) -> None:
        if not self.want_queue():
            return
        now = time.monotonic()
        if now < self._queue_at and not self.queue_poke.is_set():
            return
        self.queue_poke.clear()
        self._queue_at = now + self.QUEUE_PERIOD
        try:
            rows, note = self.read_queue(title)
        except Exception as e:
            rows, note = None, f"failed: {e}"
        if note != self._queue_note:
            self._queue_note = note
            _log.info("Playing Next search: %s, %s", note[:600], f"found {len(rows)} rows" if rows else "no queue")
            if now - self._dump_at > 30:
                self._dump_at = now
                try:
                    from .paths import data_dir
                    self.dump(data_dir() / "apple_music_ui.txt")
                except Exception:
                    pass
        self.on_queue(rows, title)

    def read_once(self) -> AMReading | None:
        if self._cache is None or time.monotonic() - self._cache["found_at"] > 10.0:
            self._cache = self._find()
        if self._cache is None:
            return None
        try:
            return self._read(self._cache)
        except Exception:
            self._cache = None  # Apple Music rebuilt its window, look again next time
            raise

    def _run(self) -> None:
        try:
            self._init_uia()
        except Exception as e:
            self.error = f"UI Automation unavailable: {e}"
            _log.error(self.error)
            return
        while not self._stop.is_set():
            period = self.IDLE_PERIOD
            if self.enabled():
                try:
                    self._handle_requests()
                    r = self.read_once()
                    self.found = r is not None and bool(r.title)
                    if r is not None:
                        self.on_reading(r)
                        period = self.PERIOD
                        self._maybe_queue(r.title)
                    self.error = ""
                except Exception as e:
                    self.error = str(e)
                    _log.debug("Apple Music read failed: %s", e)
                    period = 1.0
            self._wake.wait(period)   # a click in Continue Playing wakes the reader right away
            self._wake.clear()
