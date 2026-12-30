"""Settings, hotkey names, popup placement, and the UI with a fake engine."""
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from selection_translator import app as app_module
from selection_translator import config
from selection_translator.app import place_popup
from selection_translator.capture import Captured
from selection_translator.engines import TranslationError
from selection_translator.hotkey import canonical, parse_hotkey


class Config(unittest.TestCase):
    def test_round_trip_and_bad_values(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "s.json"
            self.assertEqual(config.load(path), config.Settings())
            s = config.Settings("claude", "ja", "Ctrl+Shift+F9", "claude-haiku-5-5")
            config.save(s, path)
            self.assertEqual(config.load(path), s)
            path.write_text('{"engine":"x","target_language":5,"hotkey":"T","claude_model":"m"}')
            self.assertEqual(config.load(path), config.Settings(claude_model="m"))
            for bad in ("{", "[]", ""):
                path.write_text(bad)
                self.assertEqual(config.load(path), config.Settings())


class HotkeyNames(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_hotkey("ctrl + alt+t"), (3, 0x54))
        self.assertEqual(parse_hotkey("F9"), (0, 0x78))
        self.assertEqual(canonical("shift+control+pagedown"), "Ctrl+Shift+Pagedown")
        for bad in ("", "T", "F", "Shift+T", "Ctrl", "Ctrl+Foo", "Ctrl+A+B", "Ctrl+C"):
            with self.assertRaises(ValueError, msg=bad):
                parse_hotkey(bad)


class Placement(unittest.TestCase):
    def test_always_inside_the_monitor(self):
        for work in ((0, 0, 1920, 1040), (-1920, 100, 0, 1180)):
            for cx in range(work[0], work[2], 97):
                for cy in range(work[1], work[3], 83):
                    x, y = place_popup((cx, cy), (500, 360), work)
                    self.assertTrue(work[0] <= x <= work[2] - 500 and work[1] <= y <= work[3] - 360)
        self.assertEqual(place_popup((100, 100), (500, 360), (0, 0, 1920, 1040)), (116, 116))


class FakeEngine:
    def __init__(self, settings, log):
        self.settings, self.log = settings, log

    def translate(self, text, target, progress):
        self.log.append((self.settings.engine, target, text, threading.current_thread()))
        time.sleep(0.3)
        if self.settings.engine == "claude":
            raise TranslationError("尚未設定 Claude 金鑰")
        return "RESULT\n" * 200


class Ui(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "s.json"
        self.log = []
        for p in (mock.patch.dict(os.environ, {"SELECTION_TRANSLATOR_CONFIG": str(self.path)}),
                  mock.patch.object(app_module.winapi, "HotkeyThread"),
                  mock.patch.object(app_module.App, "show_popup")):
            p.start()
            self.addCleanup(p.stop)
        self.app = app_module.App(lambda s: FakeEngine(s, self.log))
        self.app.root.withdraw()
        self.addCleanup(self.app.quit)

    def pump(self, until):
        longest, last, end = 0, time.monotonic(), time.monotonic() + 5
        while not until():
            self.assertLess(time.monotonic(), end, "timed out")
            self.app.root.update()
            longest, last = max(longest, time.monotonic() - last), time.monotonic()
            time.sleep(0.005)
        return longest

    def shown(self):
        return self.app.text.get("1.0", "end-1c")

    def test_translate_switch_engine_and_remember(self):
        a = self.app
        a.events.put(("captured", Captured("A wrapped line that goes on and\r\non.\r\n\r\nSecond.", "note")))
        blocked = self.pump(lambda: self.shown().startswith("RESULT"))
        self.assertLess(blocked, 0.2)  # the engine sleeps 0.3 s; the UI must not
        self.assertEqual(self.log[0][:3], ("google", "zh-TW", "A wrapped line that goes on and on.\n\nSecond."))
        self.assertIsNot(self.log[0][3], threading.main_thread())
        self.assertIn("note", a.popup_status.get())

        a.popup_engine.set("Claude")
        a.popup_engine.event_generate("<<ComboboxSelected>>")
        self.pump(lambda: "金鑰" in self.shown())
        self.assertEqual(self.log[1][0], "claude")
        self.assertEqual(self.log[1][2], self.log[0][2])
        self.assertEqual(config.load(self.path).engine, "claude")

        a.popup_engine.set("Google 翻譯")  # Google stays usable after the failure
        a.popup_engine.event_generate("<<ComboboxSelected>>")
        self.pump(lambda: self.shown().startswith("RESULT"))

    def test_closing_discards_the_result(self):
        self.app.events.put(("captured", Captured("hello")))
        self.pump(lambda: self.log)
        self.app.close_popup()
        self.pump(lambda: self.app.events.empty() and not self.log[0][3].is_alive())
        self.app.root.update()
        self.assertEqual(self.shown(), "翻譯中…")

    def test_error_message_and_rejected_hotkey(self):
        self.app.events.put(("error", "沒有偵測到選取的文字"))
        self.pump(lambda: "沒有偵測到" in self.shown())
        self.app.hotkey_var.set("Ctrl+Shift+F9")
        self.app.apply()
        self.app.hotkeys.set_hotkey.assert_called_with("Ctrl+Shift+F9")
        self.app.events.put(("hotkey", "已被其他程式占用"))
        self.pump(lambda: "占用" in self.app.main_status.get())
        self.assertEqual(config.load(self.path).hotkey, "Ctrl+Alt+T")
        self.app.hotkey_var.set("Ctrl+Shift+F9")
        self.app.apply()
        self.app.events.put(("hotkey", None))
        self.pump(lambda: "執行中" in self.app.main_status.get())
        self.assertEqual(config.load(self.path).hotkey, "Ctrl+Shift+F9")
