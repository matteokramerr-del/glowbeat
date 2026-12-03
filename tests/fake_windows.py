"""Stand ins for the Windows only libraries, shaped like their real APIs, so the logic can run here."""
import datetime as dt
import sys
import types


class Op:
    def __init__(self, value):
        self.value = value

    def get(self):
        if isinstance(self.value, Exception):
            raise self.value
        return self.value


class FakeBuffer:
    def __init__(self, capacity):
        self.capacity = capacity
        self.length = 0
        self.data = b""

    def __bytes__(self):
        return self.data


class FakeStream:
    def __init__(self, data):
        self.data = data
        self.size = len(data)
        self.closed = False

    def read_async(self, buf, count, options):
        buf.data = self.data[:count]
        buf.length = len(buf.data)
        return Op(buf)

    def close(self):
        self.closed = True


class FakeThumb:
    def __init__(self, data):
        self.data = data

    def open_read_async(self):
        return Op(FakeStream(self.data))


class FakeProps:
    def __init__(self, title, artist, album="", album_artist="", art=None):
        self.title = title
        self.artist = artist
        self.album_title = album
        self.album_artist = album_artist
        self.thumbnail = FakeThumb(art) if art else None


class FakeTimeline:
    def __init__(self, position=0.0, end=0.0, updated=None):
        self.position = dt.timedelta(seconds=position)
        self.start_time = dt.timedelta(0)
        self.end_time = dt.timedelta(seconds=end)
        self.last_updated_time = updated or dt.datetime(1601, 1, 1, tzinfo=dt.timezone.utc)


class FakeSession:
    def __init__(self, app_id, props, status=4, timeline=None):
        self.source_app_user_model_id = app_id
        self.props = props
        self.status = status
        self.timeline = timeline or FakeTimeline()

    def get_playback_info(self):
        return types.SimpleNamespace(playback_status=self.status,
                                     controls=types.SimpleNamespace(is_playback_position_enabled=False))

    def try_get_media_properties_async(self):
        return Op(self.props)

    def get_timeline_properties(self):
        return self.timeline


class FakeManager:
    sessions = []
    current = None

    @classmethod
    def request_async(cls):
        return Op(cls())

    def get_sessions(self):
        return list(FakeManager.sessions)

    def get_current_session(self):
        return FakeManager.current


def install():
    """Put fake winrt modules in sys.modules."""
    winrt = types.ModuleType("winrt")
    windows = types.ModuleType("winrt.windows")
    media = types.ModuleType("winrt.windows.media")
    control = types.ModuleType("winrt.windows.media.control")
    control.GlobalSystemMediaTransportControlsSessionManager = FakeManager
    storage = types.ModuleType("winrt.windows.storage")
    streams = types.ModuleType("winrt.windows.storage.streams")
    streams.Buffer = FakeBuffer
    streams.InputStreamOptions = types.SimpleNamespace(READ_AHEAD=2, NONE=0)
    runtime = types.ModuleType("winrt.runtime")
    runtime.MTA = 1
    runtime.init_apartment = lambda kind: None
    for name, mod in {
        "winrt": winrt, "winrt.windows": windows, "winrt.windows.media": media,
        "winrt.windows.media.control": control, "winrt.windows.storage": storage,
        "winrt.windows.storage.streams": streams, "winrt.runtime": runtime,
    }.items():
        sys.modules[name] = mod


# ---------------------------------------------------------------- UI Automation fakes
class Rect:
    def __init__(self, top, bottom):
        self.left, self.top, self.right, self.bottom = 0, top, 100, bottom


class El:
    def __init__(self, auto_id="", name="", cls="", children=None, rect=None, range_=None):
        self.auto_id = auto_id
        self.CurrentName = name
        self.cls = cls
        self.children = children or []
        self.CurrentBoundingRectangle = rect or Rect(0, 10)
        self.range = range_

    def __bool__(self):
        return True

    def _match(self, cond):
        prop, val = cond
        return (prop == 30011 and self.auto_id == val) or (prop == 30012 and self.cls == val)

    def _walk(self):
        for c in self.children:
            yield c
            yield from c._walk()

    def FindFirst(self, scope, cond):
        pool = self.children if scope == 2 else list(self._walk())
        for c in pool:
            if c._match(cond):
                return c
        return None

    def FindAll(self, scope, cond):
        pool = self.children if scope == 2 else list(self._walk())
        items = [c for c in pool if c._match(cond)]
        return types.SimpleNamespace(Length=len(items), GetElement=lambda i: items[i])

    def GetCurrentPattern(self, pid):
        return types.SimpleNamespace(QueryInterface=lambda iface: self.range) if self.range else None


class FakeUIA:
    def __init__(self, windows):
        self.windows = windows  # hwnd -> El

    def CreatePropertyCondition(self, prop, value):
        return (prop, value)

    def ElementFromHandle(self, hwnd):
        return self.windows.get(hwnd)


def apple_music_window(title, subtitle, play_label="Pause", value=42.0, maximum=200.0, times=None, swap=False):
    name_el = El("myScrollViewer", title, rect=Rect(0, 10))
    sub_el = El("myScrollViewer", subtitle, rect=Rect(12, 22))
    fields = [sub_el, name_el] if swap else [name_el, sub_el]
    lcd_children = fields + [El("LCDScrubber", range_=types.SimpleNamespace(CurrentValue=value, CurrentMaximum=maximum))]
    if times:
        lcd_children += [El("CurrentTime", times[0]), El("Duration", times[1])]
    lcd = El("LCD", children=lcd_children)
    transport = El("TransportBar", children=[El("TransportControl_PlayPauseStop", play_label), lcd])
    return El("", "Apple Music", children=[El("", children=[transport])])
