"""Capture logic against a fake clipboard with a fake clock."""
import unittest
from types import SimpleNamespace as NS

from selection_translator.capture import CaptureError, capture_selection


class FakeApi:
    def __init__(self, content="OLD", keys_until=0.0, writes=(), restore_error=False, foreign_at=None):
        self.t, self.seq, self.content = 0.0, 7, content
        self.keys_until, self.writes = keys_until, list(writes)  # [(delay after copy, content)]
        self.copied_at, self.restore_error = None, restore_error
        self.foreign_on_restore = foreign_at

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s
        while self.copied_at is not None and self.writes and self.t >= self.copied_at + self.writes[0][0]:
            self.content = self.writes.pop(0)[1]
            self.seq += 1

    def hotkey_keys_down(self):
        return self.t < self.keys_until

    def snapshot(self):
        return NS(value=self.content, lost=[])

    def sequence(self):
        return self.seq

    def send_copy(self):
        self.copied_at = self.t
        return True

    def read_text(self):
        return self.content

    def restore(self, saved, expected):
        if self.restore_error:
            raise OSError
        if self.foreign_on_restore:
            self.content, self.seq = self.foreign_on_restore, self.seq + 1
        if self.seq != expected:
            return False
        self.content, self.seq = saved.value, self.seq + 1
        return True


class Capture(unittest.TestCase):
    def test_multiline_text_and_restore(self):
        api = FakeApi(writes=[(0.1, "line 1\r\nline 2\r\nline 3")])
        self.assertEqual(capture_selection(api).text, "line 1\r\nline 2\r\nline 3")
        self.assertEqual(api.content, "OLD")

    def test_waits_for_modifier_release(self):
        api = FakeApi(keys_until=0.8, writes=[(0.05, "new")])
        self.assertEqual(capture_selection(api).text, "new")
        self.assertGreaterEqual(api.copied_at, 0.8)

    def test_keys_never_released(self):
        api = FakeApi(keys_until=99)
        with self.assertRaisesRegex(CaptureError, "放開"):
            capture_selection(api)
        self.assertIsNone(api.copied_at)

    def test_stale_clipboard_is_never_returned(self):
        api = FakeApi()
        with self.assertRaisesRegex(CaptureError, "沒有偵測到"):
            capture_selection(api)
        self.assertEqual((api.content, api.seq), ("OLD", 7))

    def test_selection_equal_to_old_clipboard_still_counts(self):
        self.assertEqual(capture_selection(FakeApi(writes=[(0.1, "OLD")])).text, "OLD")

    def test_multi_step_writer(self):
        api = FakeApi(writes=[(0.1, None), (0.14, "final")])
        self.assertEqual(capture_selection(api).text, "final")
        self.assertEqual(api.content, "OLD")

    def test_non_text_selection(self):
        api = FakeApi(writes=[(0.1, None)])
        with self.assertRaisesRegex(CaptureError, "不是文字"):
            capture_selection(api)
        self.assertEqual(api.content, "OLD")

    def test_newer_clipboard_from_someone_else_is_kept(self):
        api = FakeApi(writes=[(0.1, "sel")], foreign_at="USER COPY")
        got = capture_selection(api)
        self.assertEqual((got.text, api.content), ("sel", "USER COPY"))
        self.assertIn("沒有還原", got.notice)

    def test_restore_failure_is_reported(self):
        got = capture_selection(FakeApi(writes=[(0.1, "sel")], restore_error=True))
        self.assertEqual(got.text, "sel")
        self.assertIn("無法還原", got.notice)
