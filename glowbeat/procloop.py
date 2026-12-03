"""Listen to one app's sound only (Windows 10 2004 and newer "process loopback").

This hears exactly what Apple Music plays, no matter which speakers,
headphones or audio driver it goes to, and ignores games, calls and
system sounds. Nothing is recorded or stored; samples go straight to the
beat analyzer.
"""
from __future__ import annotations

import ctypes
import threading
from ctypes import POINTER, Structure, byref, c_int, c_long, c_uint32, c_uint64, c_ulong, c_ushort, c_void_p, wintypes

import numpy as np

from . import log

_log = log.get("procloop")

AUDCLNT_SHAREMODE_SHARED = 0
AUDCLNT_STREAMFLAGS_LOOPBACK = 0x00020000
AUDCLNT_STREAMFLAGS_EVENTCALLBACK = 0x00040000
AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM = 0x80000000
AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY = 0x08000000
AUDCLNT_BUFFERFLAGS_SILENT = 0x2
WAVE_FORMAT_IEEE_FLOAT = 3
VT_BLOB = 65
PROCESS_LOOPBACK_DEVICE = "VAD\\Process_Loopback"

SAMPLE_RATE = 48000
CHANNELS = 2


class WAVEFORMATEX(Structure):
    _pack_ = 1
    _fields_ = [("wFormatTag", c_ushort), ("nChannels", c_ushort), ("nSamplesPerSec", c_ulong),
                ("nAvgBytesPerSec", c_ulong), ("nBlockAlign", c_ushort), ("wBitsPerSample", c_ushort),
                ("cbSize", c_ushort)]


class AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS(Structure):
    _fields_ = [("TargetProcessId", c_ulong), ("ProcessLoopbackMode", c_int)]


class AUDIOCLIENT_ACTIVATION_PARAMS(Structure):
    _fields_ = [("ActivationType", c_int), ("ProcessLoopbackParams", AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS)]


class BLOB(Structure):
    _fields_ = [("cbSize", c_ulong), ("pBlobData", c_void_p)]


class PROPVARIANT_BLOB(Structure):
    _fields_ = [("vt", c_ushort), ("r1", c_ushort), ("r2", c_ushort), ("r3", c_ushort), ("blob", BLOB)]


_defs = None


def _definitions():
    """COM interface definitions, built on first use so importing this module never needs Windows."""
    global _defs
    if _defs is not None:
        return _defs
    import comtypes
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

    class IActivateAudioInterfaceAsyncOperation(IUnknown):
        _iid_ = GUID("{72A22D78-CDE4-431D-B8CC-843A71199B6D}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetActivateResult",
                      (["out"], POINTER(c_long), "activateResult"),
                      (["out"], POINTER(POINTER(IUnknown)), "activatedInterface")),
        ]

    class IActivateAudioInterfaceCompletionHandler(IUnknown):
        _iid_ = GUID("{41D949AB-9862-444A-80F6-C261334DA5EB}")
        _methods_ = [
            COMMETHOD([], HRESULT, "ActivateCompleted",
                      (["in"], POINTER(IActivateAudioInterfaceAsyncOperation), "activateOperation")),
        ]

    class IAgileObject(IUnknown):
        _iid_ = GUID("{94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90}")
        _methods_ = []

    REFERENCE_TIME = ctypes.c_longlong

    class IAudioClient(IUnknown):
        _iid_ = GUID("{1CB9AD4C-DBFA-4C32-B178-C2F568A703B2}")
        _methods_ = [
            COMMETHOD([], HRESULT, "Initialize",
                      (["in"], c_int, "ShareMode"), (["in"], wintypes.DWORD, "StreamFlags"),
                      (["in"], REFERENCE_TIME, "hnsBufferDuration"), (["in"], REFERENCE_TIME, "hnsPeriodicity"),
                      (["in"], POINTER(WAVEFORMATEX), "pFormat"), (["in"], POINTER(GUID), "AudioSessionGuid")),
            COMMETHOD([], HRESULT, "GetBufferSize", (["out"], POINTER(c_uint32), "pNumBufferFrames")),
            COMMETHOD([], HRESULT, "GetStreamLatency", (["out"], POINTER(REFERENCE_TIME), "phnsLatency")),
            COMMETHOD([], HRESULT, "GetCurrentPadding", (["out"], POINTER(c_uint32), "pNumPaddingFrames")),
            COMMETHOD([], HRESULT, "IsFormatSupported", (["in"], c_int, "ShareMode"),
                      (["in"], POINTER(WAVEFORMATEX), "pFormat"),
                      (["out"], POINTER(POINTER(WAVEFORMATEX)), "ppClosestMatch")),
            COMMETHOD([], HRESULT, "GetMixFormat", (["out"], POINTER(POINTER(WAVEFORMATEX)), "ppDeviceFormat")),
            COMMETHOD([], HRESULT, "GetDevicePeriod", (["out"], POINTER(REFERENCE_TIME), "phnsDefault"),
                      (["out"], POINTER(REFERENCE_TIME), "phnsMinimum")),
            COMMETHOD([], HRESULT, "Start"),
            COMMETHOD([], HRESULT, "Stop"),
            COMMETHOD([], HRESULT, "Reset"),
            COMMETHOD([], HRESULT, "SetEventHandle", (["in"], wintypes.HANDLE, "eventHandle")),
            COMMETHOD([], HRESULT, "GetService", (["in"], POINTER(GUID), "riid"), (["out"], POINTER(c_void_p), "ppv")),
        ]

    class IAudioCaptureClient(IUnknown):
        _iid_ = GUID("{C8ADBD64-E71E-48A0-A4DE-185C395CD317}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetBuffer",
                      (["out"], POINTER(c_void_p), "ppData"), (["out"], POINTER(c_uint32), "pNumFramesToRead"),
                      (["out"], POINTER(wintypes.DWORD), "pdwFlags"), (["out"], POINTER(c_uint64), "pu64DevicePosition"),
                      (["out"], POINTER(c_uint64), "pu64QPCPosition")),
            COMMETHOD([], HRESULT, "ReleaseBuffer", (["in"], c_uint32, "NumFramesRead")),
            COMMETHOD([], HRESULT, "GetNextPacketSize", (["out"], POINTER(c_uint32), "pNumFramesInNextPacket")),
        ]

    class Handler(comtypes.COMObject):
        _com_interfaces_ = [IActivateAudioInterfaceCompletionHandler, IAgileObject]

        def __init__(self):
            super().__init__()
            self.done = threading.Event()

        def ActivateCompleted(self, activateOperation):
            self.done.set()
            return 0

    mmdev = ctypes.WinDLL("Mmdevapi.dll")
    activate = mmdev.ActivateAudioInterfaceAsync
    activate.argtypes = [wintypes.LPCWSTR, POINTER(GUID), POINTER(PROPVARIANT_BLOB),
                         POINTER(IActivateAudioInterfaceCompletionHandler),
                         POINTER(POINTER(IActivateAudioInterfaceAsyncOperation))]
    activate.restype = HRESULT

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateEventW.argtypes = [c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateEventW.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    _defs = {
        "IAudioClient": IAudioClient, "IAudioCaptureClient": IAudioCaptureClient,
        "IActivateAudioInterfaceAsyncOperation": IActivateAudioInterfaceAsyncOperation,
        "IActivateAudioInterfaceCompletionHandler": IActivateAudioInterfaceCompletionHandler,
        "Handler": Handler, "activate": activate, "kernel32": kernel32,
    }
    return _defs


class ProcessLoopback:
    """Opens a capture stream on one process tree. Call read() in a loop."""

    def __init__(self, pid: int):
        d = _definitions()
        self.pid = pid
        self._k32 = d["kernel32"]
        params = AUDIOCLIENT_ACTIVATION_PARAMS(1, AUDIOCLIENT_PROCESS_LOOPBACK_PARAMS(pid, 0))  # include child processes
        self._params = params
        pv = PROPVARIANT_BLOB(vt=VT_BLOB)
        pv.blob.cbSize = ctypes.sizeof(params)
        pv.blob.pBlobData = ctypes.cast(ctypes.pointer(params), c_void_p)
        self._pv = pv
        handler = d["Handler"]()
        hptr = handler.QueryInterface(d["IActivateAudioInterfaceCompletionHandler"])
        op = POINTER(d["IActivateAudioInterfaceAsyncOperation"])()
        iid = d["IAudioClient"]._iid_
        d["activate"](PROCESS_LOOPBACK_DEVICE, byref(iid), byref(pv), hptr, byref(op))
        if not handler.done.wait(5.0):
            raise TimeoutError("audio activation did not finish")
        hr, unk = op.GetActivateResult()
        if hr != 0 or not unk:
            raise OSError(f"audio activation failed (0x{hr & 0xFFFFFFFF:08X})")
        self.client = unk.QueryInterface(d["IAudioClient"])
        fmt = WAVEFORMATEX(WAVE_FORMAT_IEEE_FLOAT, CHANNELS, SAMPLE_RATE, SAMPLE_RATE * CHANNELS * 4,
                           CHANNELS * 4, 32, 0)
        self._fmt = fmt
        flags = (AUDCLNT_STREAMFLAGS_LOOPBACK | AUDCLNT_STREAMFLAGS_EVENTCALLBACK
                 | AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM | AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY)
        self.client.Initialize(AUDCLNT_SHAREMODE_SHARED, flags, 2_000_000, 0, byref(fmt), None)
        self.event = self._k32.CreateEventW(None, False, False, None)
        self.client.SetEventHandle(self.event)
        ppv = self.client.GetService(byref(d["IAudioCaptureClient"]._iid_))
        self.capture = ctypes.cast(c_void_p(ppv), POINTER(d["IAudioCaptureClient"]))
        self.client.Start()
        self.sample_rate = SAMPLE_RATE
        self.channels = CHANNELS
        _log.info("listening to process %d only", pid)

    def read(self, timeout_ms: int = 200) -> np.ndarray | None:
        """Interleaved float32 samples that arrived since the last call (None when nothing came)."""
        self._k32.WaitForSingleObject(self.event, timeout_ms)
        chunks = []
        while True:
            n = self.capture.GetNextPacketSize()
            if not n:
                break
            data, frames, flags, _dev, _qpc = self.capture.GetBuffer()
            count = int(frames) * CHANNELS
            if count:
                if flags & AUDCLNT_BUFFERFLAGS_SILENT or not data:
                    chunks.append(np.zeros(count, dtype=np.float32))
                else:
                    arr = (ctypes.c_float * count).from_address(data)
                    chunks.append(np.frombuffer(arr, dtype=np.float32).copy())
            self.capture.ReleaseBuffer(frames)
        if not chunks:
            return None
        return np.concatenate(chunks)

    def close(self) -> None:
        try:
            self.client.Stop()
        except Exception:
            pass
        try:
            self._k32.CloseHandle(self.event)
        except Exception:
            pass
        self.capture = None
        self.client = None


# ---------------------------------------------------------------------- which programs are making sound
_sess = None


def _session_defs():
    global _sess
    if _sess is not None:
        return _sess
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

    class IAudioSessionControl(IUnknown):
        _iid_ = GUID("{F4B1A599-7266-4319-A8CA-E70ACB11E8CD}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetState", (["out"], POINTER(c_int), "pRetVal")),
            COMMETHOD([], HRESULT, "GetDisplayName", (["out"], POINTER(wintypes.LPWSTR), "pRetVal")),
            COMMETHOD([], HRESULT, "SetDisplayName", (["in"], wintypes.LPCWSTR, "Value"), (["in"], c_void_p, "EventContext")),
            COMMETHOD([], HRESULT, "GetIconPath", (["out"], POINTER(wintypes.LPWSTR), "pRetVal")),
            COMMETHOD([], HRESULT, "SetIconPath", (["in"], wintypes.LPCWSTR, "Value"), (["in"], c_void_p, "EventContext")),
            COMMETHOD([], HRESULT, "GetGroupingParam", (["out"], POINTER(GUID), "pRetVal")),
            COMMETHOD([], HRESULT, "SetGroupingParam", (["in"], POINTER(GUID), "Override"), (["in"], c_void_p, "EventContext")),
            COMMETHOD([], HRESULT, "RegisterAudioSessionNotification", (["in"], c_void_p, "NewNotifications")),
            COMMETHOD([], HRESULT, "UnregisterAudioSessionNotification", (["in"], c_void_p, "NewNotifications")),
        ]

    class IAudioSessionControl2(IAudioSessionControl):
        _iid_ = GUID("{BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetSessionIdentifier", (["out"], POINTER(wintypes.LPWSTR), "pRetVal")),
            COMMETHOD([], HRESULT, "GetSessionInstanceIdentifier", (["out"], POINTER(wintypes.LPWSTR), "pRetVal")),
            COMMETHOD([], HRESULT, "GetProcessId", (["out"], POINTER(wintypes.DWORD), "pRetVal")),
        ]

    class IAudioSessionEnumerator(IUnknown):
        _iid_ = GUID("{E2F5BB11-0570-40CA-ACDD-3AA01277DEE8}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(c_int), "SessionCount")),
            COMMETHOD([], HRESULT, "GetSession", (["in"], c_int, "SessionCount"),
                      (["out"], POINTER(POINTER(IAudioSessionControl)), "Session")),
        ]

    class IAudioSessionManager2(IUnknown):
        _iid_ = GUID("{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetAudioSessionControl", (["in"], POINTER(GUID), "AudioSessionGuid"),
                      (["in"], wintypes.DWORD, "StreamFlags"), (["out"], POINTER(c_void_p), "SessionControl")),
            COMMETHOD([], HRESULT, "GetSimpleAudioVolume", (["in"], POINTER(GUID), "AudioSessionGuid"),
                      (["in"], wintypes.DWORD, "StreamFlags"), (["out"], POINTER(c_void_p), "AudioVolume")),
            COMMETHOD([], HRESULT, "GetSessionEnumerator", (["out"], POINTER(POINTER(IAudioSessionEnumerator)), "SessionEnum")),
        ]

    class IMMDevice(IUnknown):
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = [
            COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], wintypes.DWORD, "dwClsCtx"),
                      (["in"], c_void_p, "pActivationParams"), (["out"], POINTER(c_void_p), "ppInterface")),
            COMMETHOD([], HRESULT, "OpenPropertyStore", (["in"], wintypes.DWORD, "stgmAccess"), (["out"], POINTER(c_void_p), "ppProperties")),
            COMMETHOD([], HRESULT, "GetId", (["out"], POINTER(wintypes.LPWSTR), "ppstrId")),
            COMMETHOD([], HRESULT, "GetState", (["out"], POINTER(wintypes.DWORD), "pdwState")),
        ]

    class IMMDeviceCollection(IUnknown):
        _iid_ = GUID("{0BD7A1BE-7A1A-44DB-8397-CC5392387B5E}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetCount", (["out"], POINTER(c_uint32), "pcDevices")),
            COMMETHOD([], HRESULT, "Item", (["in"], c_uint32, "nDevice"), (["out"], POINTER(POINTER(IMMDevice)), "ppDevice")),
        ]

    class IMMDeviceEnumerator(IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = [
            COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], c_int, "dataFlow"), (["in"], wintypes.DWORD, "dwStateMask"),
                      (["out"], POINTER(POINTER(IMMDeviceCollection)), "ppDevices")),
        ]

    _sess = {"IAudioSessionControl2": IAudioSessionControl2, "IAudioSessionManager2": IAudioSessionManager2,
             "IMMDeviceEnumerator": IMMDeviceEnumerator,
             "CLSID": GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")}
    return _sess


def audio_sessions() -> list[dict]:
    """Every program with an audio session on any output: pid, exe, state (1 = playing now)."""
    import comtypes
    from . import winutil
    d = _session_defs()
    enum = comtypes.CoCreateInstance(d["CLSID"], interface=d["IMMDeviceEnumerator"], clsctx=comtypes.CLSCTX_ALL)
    devices = enum.EnumAudioEndpoints(0, 1)  # render endpoints that are active
    out = []
    for i in range(devices.GetCount()):
        dev = devices.Item(i)
        ptr = dev.Activate(byref(d["IAudioSessionManager2"]._iid_), comtypes.CLSCTX_ALL, None)
        mgr = ctypes.cast(c_void_p(ptr), POINTER(d["IAudioSessionManager2"]))
        sessions = mgr.GetSessionEnumerator()
        for k in range(sessions.GetCount()):
            ctl = sessions.GetSession(k).QueryInterface(d["IAudioSessionControl2"])
            try:
                pid = int(ctl.GetProcessId())
            except Exception:
                pid = 0
            out.append({"pid": pid, "exe": winutil.process_name(pid) if pid else "", "state": int(ctl.GetState())})
    return out
