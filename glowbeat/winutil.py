"""Small Windows helpers built on ctypes. Every function is safe to call on other systems."""
from __future__ import annotations

import os
import sys

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)

    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", RECT), ("rcWork", RECT),
                    ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]

    class SYSTEM_POWER_STATUS(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte),
                    ("BatteryLifePercent", ctypes.c_ubyte), ("SystemStatusFlag", ctypes.c_ubyte),
                    ("BatteryLifeTime", wintypes.DWORD), ("BatteryFullLifeTime", wintypes.DWORD)]

    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.MonitorFromWindow.restype = wintypes.HANDLE
    user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MONITORINFOEXW)]
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    shell32.SHQueryUserNotificationState.argtypes = [ctypes.POINTER(ctypes.c_int)]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongW.restype = ctypes.c_long
    user32.IsZoomed.argtypes = [wintypes.HWND]
    kernel32.GetSystemPowerStatus.argtypes = [ctypes.POINTER(SYSTEM_POWER_STATUS)]
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, wintypes.UINT]

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", wintypes.WCHAR * 260)]

    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    MONITOR_DEFAULTTONULL = 0
    GA_ROOT = 2
    SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow",
                     "XamlExplorerHostIslandWindow", "TopLevelWindowForOverflowXamlIsland", "NotifyIconOverflowWindow"}


def process_name(pid: int) -> str:
    if not IS_WINDOWS:
        return ""
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
        return ""
    finally:
        kernel32.CloseHandle(h)


def find_process(exe_name: str) -> int | None:
    """PID of the top process named exe_name (children are included by process loopback)."""
    if not IS_WINDOWS or not exe_name:
        return None
    exe_name = exe_name.lower()
    snap = kernel32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if not snap or snap == wintypes.HANDLE(-1).value:
        return None
    procs = []
    try:
        e = PROCESSENTRY32W()
        e.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = kernel32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            if e.szExeFile.lower() == exe_name:
                procs.append((int(e.th32ProcessID), int(e.th32ParentProcessID)))
            ok = kernel32.Process32NextW(snap, ctypes.byref(e))
    finally:
        kernel32.CloseHandle(snap)
    if not procs:
        return None
    pids = {p for p, _ in procs}
    roots = [p for p, parent in procs if parent not in pids]
    return (roots or [procs[0][0]])[0]


def terminate_other_instances() -> int:
    """Stop other copies of this exact Python (Glowbeat's own private one). Returns how many."""
    if not IS_WINDOWS:
        return 0
    me = os.getpid()
    mine = os.path.abspath(sys.executable).lower()
    name = os.path.basename(mine)
    snap = kernel32.CreateToolhelp32Snapshot(0x2, 0)
    pids = []
    try:
        e = PROCESSENTRY32W()
        e.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = kernel32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            if e.szExeFile.lower() in (name, "pythonw.exe", "python.exe") and int(e.th32ProcessID) != me:
                pids.append(int(e.th32ProcessID))
            ok = kernel32.Process32NextW(snap, ctypes.byref(e))
    finally:
        kernel32.CloseHandle(snap)
    stopped = 0
    base = os.path.dirname(mine)
    for pid in pids:
        h = kernel32.OpenProcess(0x1000 | 0x0001, False, pid)  # QUERY_LIMITED_INFORMATION | TERMINATE
        if not h:
            continue
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(1024)
            if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                if os.path.dirname(buf.value.lower()) == base:  # same private environment: an older Glowbeat
                    if kernel32.TerminateProcess(h, 0):
                        stopped += 1
        finally:
            kernel32.CloseHandle(h)
    return stopped


def exe_for_app_id(app_id: str) -> str | None:
    """Which program to listen to for a Windows media session id."""
    a = (app_id or "").lower()
    if "applemusic" in a:
        return "applemusic.exe"
    if "itunes" in a:
        return "itunes.exe"
    if "spotify" in a:
        return "spotify.exe"
    if a.endswith(".exe"):
        return a.rsplit("\\", 1)[-1]
    from .services import for_app_id   # TIDAL, Deezer, Amazon Music report under their own ids
    svc = for_app_id(a)
    if svc is not None and svc.win_exes:
        return svc.win_exes[0]
    for key, exe in (("msedge", "msedge.exe"), ("chrome", "chrome.exe"), ("firefox", "firefox.exe"),
                     ("opera", "opera.exe"), ("brave", "brave.exe")):
        if key in a:
            return exe
    return None


def window_pid(hwnd) -> int:
    pid = wintypes.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def window_class(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def window_title(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def windows_of_process(exe_name: str) -> list:
    """Visible top level windows that belong to a process with this exe name."""
    if not IS_WINDOWS:
        return []
    exe_name = exe_name.lower()
    found = []
    names: dict[int, str] = {}

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            pid = window_pid(hwnd)
            if pid not in names:
                names[pid] = process_name(pid)
            if names[pid] == exe_name:
                found.append(hwnd)
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return found


def monitor_of(hwnd: int) -> int | None:
    """HMONITOR of the screen a window sits on."""
    if not IS_WINDOWS or not hwnd:
        return None
    try:
        mon = user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
        return int(mon) if mon else None
    except Exception:
        return None


def fullscreen_monitor() -> int | None:
    """HMONITOR of the screen covered by a full screen app (game, video, slideshow), if any."""
    if not IS_WINDOWS:
        return None
    try:
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        root = user32.GetAncestor(hwnd, GA_ROOT) or hwnd
        if window_pid(root) == os.getpid():
            return None
        if window_class(root) in SHELL_CLASSES:
            return None
        rect = RECT()
        if not user32.GetWindowRect(root, ctypes.byref(rect)):
            return None
        mon = user32.MonitorFromWindow(root, MONITOR_DEFAULTTONULL)
        if not mon:
            return None
        mi = MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if not user32.GetMonitorInfoW(mon, ctypes.byref(mi)):
            return None
        m = mi.rcMonitor
        covers = rect.left <= m.left and rect.top <= m.top and rect.right >= m.right and rect.bottom >= m.bottom
        if covers:
            style = user32.GetWindowLongW(root, -16) & 0xFFFFFFFF
            has_caption = (style & 0x00C00000) == 0x00C00000
            if user32.IsZoomed(root) and has_caption:
                return None  # an ordinary maximised window (auto hide taskbar), not full screen
            return int(mon)
        # Exclusive full screen games and presentations
        state = ctypes.c_int(0)
        if shell32.SHQueryUserNotificationState(ctypes.byref(state)) == 0 and state.value in (3, 4):
            # 3 Direct3D exclusive full screen, 4 presentation mode
            return int(mon)
    except Exception:
        return None
    return None


def keep_on_top(hwnds) -> None:
    """Put our click-through windows back above everything (the taskbar can cover them after a click)."""
    if not IS_WINDOWS:
        return
    flags = 0x0001 | 0x0002 | 0x0010 | 0x0200  # NOSIZE NOMOVE NOACTIVATE NOOWNERZORDER
    for h in hwnds:
        try:
            user32.SetWindowPos(h, wintypes.HWND(-1), 0, 0, 0, 0, flags)
        except Exception:
            pass


def on_battery() -> bool:
    if not IS_WINDOWS:
        return False
    st = SYSTEM_POWER_STATUS()
    if kernel32.GetSystemPowerStatus(ctypes.byref(st)):
        return st.ACLineStatus == 0
    return False


# ---------------------------------------------------------------------- desktop wallpaper layer
if IS_WINDOWS:
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowExW.restype = wintypes.HWND
    user32.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
                                           wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]
    user32.SendMessageTimeoutW.restype = ctypes.c_size_t
    user32.SetParent.argtypes = [wintypes.HWND, wintypes.HWND]
    user32.SetParent.restype = wintypes.HWND
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetParent.restype = wintypes.HWND
    user32.MoveWindow.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.BOOL]
    user32.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.c_void_p, ctypes.c_void_p, wintypes.LPARAM]
    user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    user32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.COLORREF, ctypes.c_ubyte, wintypes.DWORD]
    user32.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT]


def monitor_rects() -> dict:
    """Device name (like DISPLAY1 with its \\\\.\\ prefix) -> physical rect (left, top, right, bottom)."""
    if not IS_WINDOWS:
        return {}
    out = {}
    MONITORENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HANDLE, wintypes.HDC, ctypes.POINTER(RECT), wintypes.LPARAM)

    def cb(hmon, hdc, lprect, lparam):
        mi = MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            r = mi.rcMonitor
            out[mi.szDevice] = (r.left, r.top, r.right, r.bottom)
        return True

    user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(cb), 0)
    return out


def _children(parent, cls):
    found = []
    h = None
    while True:
        h = user32.FindWindowExW(parent, h, cls, None)
        if not h:
            break
        found.append(h)
    return found


def _top_level_with_defview() -> list:
    found = []

    def cb(hwnd, _):
        if user32.FindWindowExW(hwnd, None, "SHELLDLL_DefView", None):
            found.append(hwnd)
        return True
    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return found


def desktop_layer() -> dict | None:
    """Find where a window must go to sit behind the desktop icons.

    Classic desktop (Windows 10, Windows 11 up to 23H2): the icons live in a top level
    WorkerW and an empty WorkerW right behind it is the parent to use.
    Raised desktop (Windows 11 24H2 and newer): the icons stay in Progman, which has
    no redirection surface; our window must be a layered child of Progman placed
    directly under the icons.
    """
    if not IS_WINDOWS:
        return None
    progman = user32.FindWindowW("Progman", None)
    if not progman:
        return None
    res = ctypes.c_size_t(0)
    user32.SendMessageTimeoutW(progman, 0x052C, 0xD, 0x1, 0, 1000, ctypes.byref(res))
    user32.SendMessageTimeoutW(progman, 0x052C, 0, 0, 0, 1000, ctypes.byref(res))
    ex = user32.GetWindowLongPtrW(progman, -20)
    defview = user32.FindWindowExW(progman, None, "SHELLDLL_DefView", None)
    hosts = [h for h in _top_level_with_defview() if h != progman]
    raised = bool(ex & 0x00200000) or (defview and not hosts)
    if raised and defview:
        return {"mode": "raised", "parent": progman, "above": defview}
    for host in hosts:
        target = user32.FindWindowExW(None, host, "WorkerW", None)
        if target:
            return {"mode": "classic", "parent": target}
    return None


def monitor_rect_at(x: int, y: int) -> tuple | None:
    """Physical rect of the monitor whose top left corner is (x, y), or the nearest one.

    Qt keeps each monitor's top left corner in real pixels, so this matches Qt screens to Windows monitors.
    """
    rects = list(monitor_rects().values())
    if not rects:
        return None
    return min(rects, key=lambda r: abs(r[0] - x) + abs(r[1] - y))


def attach_to_desktop(hwnd: int, rect: tuple | None) -> str:
    """Put a window behind the desktop icons, covering rect (physical left, top, right, bottom).
    Returns '' or an error."""
    if not IS_WINDOWS:
        return "not Windows"
    if not rect:
        return "monitor not found"
    layer = desktop_layer()
    if not layer:
        return "desktop layer not found"
    parent = layer["parent"]
    GWL_STYLE, GWL_EXSTYLE = -16, -20
    WS_CHILD, WS_POPUP = 0x40000000, 0x80000000
    style = user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
    user32.SetWindowLongPtrW(hwnd, GWL_STYLE, (style | WS_CHILD) & ~WS_POPUP)
    # Layered and opaque BEFORE it joins the desktop. On the raised desktop (Windows 11 24H2)
    # Progman has no drawing surface of its own, so a child that is not layered is never drawn.
    ex = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    if not ex & 0x00080000:
        user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex | 0x00080000)  # WS_EX_LAYERED
    user32.SetLayeredWindowAttributes(hwnd, 0, 255, 0x2)              # LWA_ALPHA, fully opaque
    if user32.GetParent(hwnd) != parent and not user32.SetParent(hwnd, parent):
        return f"SetParent failed ({ctypes.get_last_error()})"
    pt = wintypes.POINT(rect[0], rect[1])
    user32.ScreenToClient(parent, ctypes.byref(pt))
    user32.MoveWindow(hwnd, pt.x, pt.y, rect[2] - rect[0], rect[3] - rect[1], True)
    flags = 0x0001 | 0x0002 | 0x0010  # NOSIZE NOMOVE NOACTIVATE
    if layer["mode"] == "raised":
        user32.SetWindowPos(hwnd, layer["above"], 0, 0, 0, 0, flags)   # directly under the icons
    return ""


def is_layered(hwnd: int) -> bool:
    if not IS_WINDOWS:
        return True
    return bool(user32.GetWindowLongPtrW(hwnd, -20) & 0x00080000)


def describe_desktop(hwnd: int) -> str:
    """Text picture of the desktop window stack, for the log."""
    if not IS_WINDOWS:
        return ""
    user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetWindow.restype = wintypes.HWND
    progman = user32.FindWindowW("Progman", None)
    parts = [f"progman ex=0x{user32.GetWindowLongPtrW(progman, -20) & 0xFFFFFFFF:08x}"]
    child = user32.GetWindow(progman, 5)  # GW_CHILD, top of z order first
    n = 0
    while child and n < 30:
        r = RECT()
        user32.GetWindowRect(child, ctypes.byref(r))
        me = " (glowbeat)" if child == hwnd else ""
        parts.append(f"{window_class(child)}{me} vis={int(bool(user32.IsWindowVisible(child)))} "
                     f"{r.left},{r.top},{r.right},{r.bottom}")
        child = user32.GetWindow(child, 2)  # GW_HWNDNEXT
        n += 1
    parent = user32.GetParent(hwnd)
    ours = user32.GetWindowLongPtrW(hwnd, -20) & 0xFFFFFFFF
    parts.append(f"our parent={window_class(parent) if parent else None} ex=0x{ours:08x}")
    return " | ".join(parts)


def still_attached(hwnd: int) -> bool:
    if not IS_WINDOWS:
        return False
    parent = user32.GetParent(hwnd)
    return bool(parent) and bool(user32.IsWindow(parent))


def wallpaper_path() -> str:
    if not IS_WINDOWS:
        return ""
    buf = ctypes.create_unicode_buffer(520)
    if user32.SystemParametersInfoW(0x0073, 520, buf, 0):  # SPI_GETDESKWALLPAPER
        return buf.value
    return ""


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def set_start_with_windows(enabled: bool, command: str, name: str = "Glowbeat") -> bool:
    if not IS_WINDOWS:
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if enabled:
                winreg.SetValueEx(k, name, 0, winreg.REG_SZ, command)
            else:
                try:
                    winreg.DeleteValue(k, name)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False


def launch_command() -> str:
    """Command line that starts this app without a console window."""
    exe = sys.executable
    if os.path.basename(exe).lower() == "glowbeat.exe":
        return f'"{exe}"'

    if exe.lower().endswith("python.exe"):
        w = exe[:-10] + "pythonw.exe"
        if os.path.exists(w):
            exe = w
    app_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return f'"{exe}" "{os.path.join(app_dir, "run_glowbeat.pyw")}"'
