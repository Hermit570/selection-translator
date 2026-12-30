import ctypes
import queue
import subprocess
import sys
import unittest
from pathlib import Path

from selection_translator import winapi

ROOT = Path(__file__).resolve().parent.parent


class RealClipboard(unittest.TestCase):
    def test_round_trip_in_private_window_station(self):
        r = subprocess.run([sys.executable, "-m", "tests.clipboard_child"], cwd=ROOT,
                           capture_output=True, text=True, timeout=60)
        if r.returncode == 77:
            self.skipTest("cannot create a private window station")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("isolated clipboard ok", r.stdout)


class Hotkey(unittest.TestCase):
    def test_input_struct_size(self):
        self.assertEqual(ctypes.sizeof(winapi._INPUT), 40 if sys.maxsize > 2**32 else 28)

    def test_conflict_is_reported_and_old_hotkey_kept(self):
        first, second = queue.Queue(), queue.Queue()
        a = winapi.HotkeyThread("Ctrl+Alt+Shift+F23", first)
        b = winapi.HotkeyThread("Ctrl+Alt+Shift+F22", second)
        a.start()
        self.assertEqual(first.get(timeout=5), ("hotkey", None))
        b.start()
        try:
            self.assertEqual(second.get(timeout=5), ("hotkey", None))
            b.set_hotkey("Ctrl+Alt+Shift+F23")
            kind, message = second.get(timeout=5)
            self.assertEqual(kind, "hotkey")
            self.assertIn("占用", message)
            self.assertIn("目前仍使用 Ctrl+Alt+Shift+F22", message)
        finally:
            a.stop()
            b.stop()
        self.assertFalse(a.is_alive() or b.is_alive())
