"""Win32 access through ctypes: clipboard, key simulation, hotkey thread, monitors."""
import ctypes
import queue
import threading
import time
from ctypes import wintypes as w
from dataclasses import dataclass, field

from .capture import CaptureError, capture_selection
from .hotkey import parse_hotkey

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)


def _sig(dll, name, result, *args):
    f = getattr(dll, name)
    f.restype, f.argtypes = result, args
    return f


_OpenClipboard = _sig(user32, "OpenClipboard", w.BOOL, w.HWND)
_CloseClipboard = _sig(user32, "CloseClipboard", w.BOOL)
_EmptyClipboard = _sig(user32, "EmptyClipboard", w.BOOL)
_EnumFormats = _sig(user32, "EnumClipboardFormats", w.UINT, w.UINT)
_GetData = _sig(user32, "GetClipboardData", w.HANDLE, w.UINT)
_SetData = _sig(user32, "SetClipboardData", w.HANDLE, w.UINT, w.HANDLE)
_FormatName = _sig(user32, "GetClipboardFormatNameW", ctypes.c_int, w.UINT, w.LPWSTR, ctypes.c_int)
_Sequence = _sig(user32, "GetClipboardSequenceNumber", w.DWORD)
_KeyState = _sig(user32, "GetAsyncKeyState", ctypes.c_short, ctypes.c_int)
_Foreground = _sig(user32, "GetForegroundWindow", w.HWND)
_ClassName = _sig(user32, "GetClassNameW", ctypes.c_int, w.HWND, w.LPWSTR, ctypes.c_int)
_CreateWindow = _sig(user32, "CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
                     ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                     w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID)
_DestroyWindow = _sig(user32, "DestroyWindow", w.BOOL, w.HWND)
_RegisterHotKey = _sig(user32, "RegisterHotKey", w.BOOL, w.HWND, ctypes.c_int, w.UINT, w.UINT)
_UnregisterHotKey = _sig(user32, "UnregisterHotKey", w.BOOL, w.HWND, ctypes.c_int)
_GetMessage = _sig(user32, "GetMessageW", ctypes.c_int, ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT)
_PeekMessage = _sig(user32, "PeekMessageW", w.BOOL, ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT)
_Dispatch = _sig(user32, "DispatchMessageW", ctypes.c_ssize_t, ctypes.POINTER(w.MSG))
_PostThread = _sig(user32, "PostThreadMessageW", w.BOOL, w.DWORD, w.UINT, w.WPARAM, w.LPARAM)
_GlobalAlloc = _sig(kernel32, "GlobalAlloc", w.HGLOBAL, w.UINT, ctypes.c_size_t)
_GlobalFree = _sig(kernel32, "GlobalFree", w.HGLOBAL, w.HGLOBAL)
_GlobalLock = _sig(kernel32, "GlobalLock", w.LPVOID, w.HGLOBAL)
_GlobalUnlock = _sig(kernel32, "GlobalUnlock", w.BOOL, w.HGLOBAL)
_GlobalSize = _sig(kernel32, "GlobalSize", ctypes.c_size_t, w.HGLOBAL)
_GetEmf = _sig(gdi32, "GetEnhMetaFileBits", w.UINT, w.HANDLE, w.UINT, w.LPVOID)
_SetEmf = _sig(gdi32, "SetEnhMetaFileBits", w.HANDLE, w.UINT, w.LPVOID)
_DeleteEmf = _sig(gdi32, "DeleteEnhMetaFile", w.BOOL, w.HANDLE)

CF_UNICODETEXT, CF_ENHMETAFILE = 13, 14
# Windows rebuilds these from CF_DIB / CF_ENHMETAFILE, which are saved.
_DERIVED = {2, 3, 9}
# Live OLE handles, meaningless once the owner has lost the clipboard.
_OLE_LIVE = {"DataObject", "Ole Private Data"}


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", w.WORD), ("wScan", w.WORD), ("dwFlags", w.DWORD),
                ("time", w.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("pad", ctypes.c_byte * (32 if ctypes.sizeof(ctypes.c_void_p) == 8 else 24))]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", w.DWORD), ("u", _INPUTUNION)]


_SendInput = _sig(user32, "SendInput", w.UINT, w.UINT, ctypes.POINTER(_INPUT), ctypes.c_int)
_MapKey = _sig(user32, "MapVirtualKeyW", w.UINT, w.UINT, w.UINT)

VK_CONTROL, VK_C, VK_INSERT = 0x11, 0x43, 0x2D


def send_keys(events):
    """events: [(virtual key, is_down)]. True when Windows accepted all of them."""
    inputs = (_INPUT * len(events))()
    for item, (vk, down) in zip(inputs, events):
        item.type = 1
        flags = (0 if down else 2) | (1 if vk == VK_INSERT else 0)
        item.u.ki = _KEYBDINPUT(vk, _MapKey(vk, 0), flags, 0, 0)
    return _SendInput(len(inputs), inputs, ctypes.sizeof(_INPUT)) == len(inputs)


def _is_terminal(hwnd):
    buf = ctypes.create_unicode_buffer(128)
    _ClassName(hwnd, buf, 128)
    return buf.value in ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "mintty",
                         "PuTTY", "VirtualConsoleClass")


@dataclass
class Snapshot:
    data: list = field(default_factory=list, repr=False)  # [(format, bytes)]
    lost: list = field(default_factory=list)              # format ids


class WinClipboard:
    """Must be created and used on one thread; it owns a hidden window there."""

    now = staticmethod(time.monotonic)

    def __init__(self):
        self._hwnd = _CreateWindow(0, "STATIC", None, 0, 0, 0, 0, 0, w.HWND(-3), None, None, None)
        if not self._hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        self.hotkey_vk = 0

    def close(self):
        _DestroyWindow(self._hwnd)

    def sleep(self, seconds):
        # After a restore we own the clipboard, and the next program to copy sends our
        # window a message. It must be handled, or that program blocks.
        msg = w.MSG()
        while _PeekMessage(ctypes.byref(msg), self._hwnd, 0, 0, 1):
            _Dispatch(ctypes.byref(msg))
        time.sleep(seconds)

    def sequence(self):
        return _Sequence()

    def hotkey_keys_down(self):
        keys = (0x10, 0x11, 0x12, 0x5B, 0x5C) + ((self.hotkey_vk,) if self.hotkey_vk else ())
        return any(_KeyState(k) & 0x8000 for k in keys)

    def send_copy(self):
        hwnd = _Foreground()
        # Ctrl+C would interrupt a program in a terminal when nothing is selected.
        key = VK_INSERT if hwnd and _is_terminal(hwnd) else VK_C
        return send_keys([(VK_CONTROL, True), (key, True), (key, False), (VK_CONTROL, False)])

    def _open(self):
        for _ in range(40):
            if _OpenClipboard(self._hwnd):
                return
            self.sleep(0.015)
        raise OSError("clipboard busy")

    def snapshot(self):
        snap = Snapshot()
        self._open()
        try:
            fmt = _EnumFormats(0)
            while fmt:
                self._save(fmt, snap)
                fmt = _EnumFormats(fmt)
        finally:
            _CloseClipboard()
        return snap

    @staticmethod
    def _save(fmt, snap):
        if fmt in _DERIVED:
            return
        if fmt >= 0xC000:
            name = ctypes.create_unicode_buffer(256)
            _FormatName(fmt, name, 256)
            if name.value in _OLE_LIVE:
                return
        elif fmt == 0x80 or 0x82 <= fmt <= 0x8E or 0x200 <= fmt <= 0x3FF:
            snap.lost.append(fmt)  # owner-drawn or private handles
            return
        handle = _GetData(fmt)
        if not handle:
            snap.lost.append(fmt)
            return
        if fmt == CF_ENHMETAFILE:
            buf = ctypes.create_string_buffer(_GetEmf(handle, 0, None) or 1)
            if _GetEmf(handle, len(buf), buf):
                snap.data.append((fmt, buf.raw))
            else:
                snap.lost.append(fmt)
            return
        size = _GlobalSize(handle)
        pointer = _GlobalLock(handle) if size else None
        if not pointer:
            snap.lost.append(fmt)
            return
        try:
            snap.data.append((fmt, ctypes.string_at(pointer, size)))
        finally:
            _GlobalUnlock(handle)

    def read_text(self):
        """Unicode text on the clipboard, or None when it holds no text."""
        self._open()
        try:
            handle = _GetData(CF_UNICODETEXT)
            pointer = _GlobalLock(handle) if handle else None
            if not pointer:
                return None
            try:
                raw = ctypes.string_at(pointer, _GlobalSize(handle) & ~1)
            finally:
                _GlobalUnlock(handle)
            return raw.decode("utf-16-le", "replace").split("\0", 1)[0]
        finally:
            _CloseClipboard()

    def restore(self, snap, expected_sequence):
        """Put `snap` back. False when somebody else changed the clipboard meanwhile."""
        self._open()
        try:
            if _Sequence() != expected_sequence:
                return False
            if not _EmptyClipboard():
                raise ctypes.WinError(ctypes.get_last_error())
            for fmt, data in snap.data:
                if not self._put(fmt, data):
                    snap.lost.append(fmt)
            return True
        finally:
            _CloseClipboard()

    @staticmethod
    def _put(fmt, data):
        if fmt == CF_ENHMETAFILE:
            handle = _SetEmf(len(data), data)
            ok = bool(handle and _SetData(fmt, handle))
            if handle and not ok:
                _DeleteEmf(handle)
            return ok
        handle = _GlobalAlloc(2, len(data))
        if not handle:
            return False
        ctypes.memmove(_GlobalLock(handle), data, len(data))
        _GlobalUnlock(handle)
        if _SetData(fmt, handle):
            return True
        _GlobalFree(handle)
        return False


WM_HOTKEY, WM_APP = 0x0312, 0x8000


class HotkeyThread(threading.Thread):
    """Owns the hotkey and does the capturing, so the UI thread never waits.

    Results go to `events` as ("captured", Captured), ("error", message) and
    ("hotkey", None | message).
    """

    def __init__(self, hotkey, events):
        super().__init__(daemon=True)
        self._events = events
        self._commands = queue.Queue()
        self._commands.put(hotkey)
        self._ready = threading.Event()
        self._id = None

    def set_hotkey(self, hotkey):
        self._commands.put(hotkey)
        self._wake()

    def stop(self):
        self._commands.put(None)
        self._wake()
        self.join(5)

    def _wake(self):
        self._ready.wait(5)
        _PostThread(self._id, WM_APP, 0, 0)

    def run(self):
        msg = w.MSG()
        _PeekMessage(ctypes.byref(msg), None, 0, 0, 0)  # creates the message queue
        self._id = kernel32.GetCurrentThreadId()
        api = WinClipboard()
        self._ready.set()
        current = None
        running = True
        while running:
            while not self._commands.empty():
                wanted = self._commands.get()
                if wanted is None:
                    running = False
                    break
                current = self._register(wanted, current, api)
            if not running or _GetMessage(ctypes.byref(msg), None, 0, 0) <= 0:
                break
            if msg.message == WM_HOTKEY:
                self._capture(api)
                while _PeekMessage(ctypes.byref(msg), None, WM_HOTKEY, WM_HOTKEY, 1):
                    pass  # presses made during the capture
            else:
                _Dispatch(ctypes.byref(msg))
        if current:
            _UnregisterHotKey(None, 1)
        api.close()

    def _register(self, wanted, current, api):
        """Switch hotkeys; on failure keep the one that worked."""
        def register(name):
            mods, vk = parse_hotkey(name)
            if _RegisterHotKey(None, 1, mods | 0x4000, vk):  # MOD_NOREPEAT
                api.hotkey_vk = vk
                return True
            return False

        if current:
            _UnregisterHotKey(None, 1)
        if register(wanted):
            self._events.put(("hotkey", None))
            return wanted
        message = f"無法使用快速鍵 {wanted}：可能已被其他程式占用。請換一個組合。"
        if current and register(current):
            message += f"\n目前仍使用 {current}。"
        else:
            current = None
        self._events.put(("hotkey", message))
        return current

    def _capture(self, api):
        try:
            self._events.put(("captured", capture_selection(api)))
        except CaptureError as e:
            self._events.put(("error", str(e)))
        except Exception as e:  # keep the hotkey alive; the type name holds no user text
            self._events.put(("error", f"擷取文字時發生未預期的錯誤（{type(e).__name__}）。"))


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("rcMonitor", w.RECT), ("rcWork", w.RECT), ("dwFlags", w.DWORD)]


_MonitorFromPoint = _sig(user32, "MonitorFromPoint", w.HANDLE, w.POINT, w.DWORD)
_GetMonitorInfo = _sig(user32, "GetMonitorInfoW", w.BOOL, w.HANDLE, ctypes.POINTER(_MONITORINFO))
_GetCursorPos = _sig(user32, "GetCursorPos", w.BOOL, ctypes.POINTER(w.POINT))


def cursor_and_work_area():
    """((x, y), (left, top, right, bottom)) for the monitor that has the cursor."""
    p = w.POINT()
    _GetCursorPos(ctypes.byref(p))
    info = _MONITORINFO(cbSize=ctypes.sizeof(_MONITORINFO))
    _GetMonitorInfo(_MonitorFromPoint(p, 2), ctypes.byref(info))
    r = info.rcWork
    return (p.x, p.y), (r.left, r.top, r.right, r.bottom)


def enable_dpi_awareness():
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(1)
    except (OSError, AttributeError):
        pass
