"""Run by test_winapi. Tests the real Win32 clipboard code inside a private window
station, which has its own clipboard, so the user's clipboard is never touched."""
import ctypes
import sys
from ctypes import wintypes as w

u = ctypes.WinDLL("user32", use_last_error=True)
u.CreateWindowStationW.restype = u.CreateDesktopW.restype = w.HANDLE
u.CreateWindowStationW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID]
u.CreateDesktopW.argtypes = [w.LPCWSTR, w.LPCWSTR, w.LPVOID, w.DWORD, w.DWORD, w.LPVOID]
u.SetProcessWindowStation.argtypes = u.SetThreadDesktop.argtypes = [w.HANDLE]
station = u.CreateWindowStationW(None, 0, 0x37F, None)
if not station or not u.SetProcessWindowStation(station):
    sys.exit(77)  # not isolated: do nothing
desktop = u.CreateDesktopW("test", None, None, 0, 0x1FF, None)
if not desktop or not u.SetThreadDesktop(desktop):
    sys.exit(77)

from selection_translator import winapi  # noqa: E402
from selection_translator.capture import capture_selection  # noqa: E402

api = winapi.WinClipboard()
u.RegisterClipboardFormatW.argtypes = [w.LPCWSTR]
html = u.RegisterClipboardFormatW("HTML Format")


def put(items):
    assert api.restore(winapi.Snapshot(items), api.sequence())


dib = (b"\x28\0\0\0\x01\0\0\0\x01\0\0\0\x01\0\x18\0" + b"\0" * 24) + b"\x01\x02\x03\0"
original = [(13, "使用者的\r\n剪貼簿 \U0001f600\0".encode("utf-16-le")),
            (html, b"<b>rich</b>\0"), (8, dib)]
put(original)


def simulated_copy():
    put([(13, "first line\r\nsecond line\r\nthird line\0".encode("utf-16-le"))])
    return True


api.send_copy = simulated_copy
api.hotkey_keys_down = lambda: False
got = capture_selection(api)
assert got.text == "first line\r\nsecond line\r\nthird line"
assert got.notice == "", got.notice
after = dict(api.snapshot().data)
for fmt, data in original:
    assert after[fmt][:len(data)] == data, fmt

put([])  # an empty clipboard is restored as empty
got = capture_selection(api)
assert api.snapshot().data == [] and api.read_text() is None

put(original)
sequence = api.sequence()
put([(13, "someone else\0".encode("utf-16-le"))])
assert api.restore(winapi.Snapshot(original), sequence) is False
assert api.read_text() == "someone else"
print("isolated clipboard ok")
