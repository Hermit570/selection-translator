"""Get the selected text by simulating Copy, then put the old clipboard back.

`api` is winapi.WinClipboard in the program and a fake in the tests.
"""
from dataclasses import dataclass


class CaptureError(Exception):
    """str(error) is a message for the user."""


@dataclass
class Captured:
    text: str
    notice: str = ""


def capture_selection(api, release_timeout=3.0, copy_timeout=1.5, settle=0.06, poll=0.015):
    def wait(condition, timeout):
        deadline = api.now() + timeout
        while not condition():
            if api.now() >= deadline:
                return False
            api.sleep(poll)
        return True

    if not wait(lambda: not api.hotkey_keys_down(), release_timeout):
        raise CaptureError("請放開快速鍵後再試一次。")

    try:
        saved = api.snapshot()
    except OSError:
        raise CaptureError("剪貼簿正被其他程式使用，請再試一次。") from None
    before = api.sequence()
    if not api.send_copy():
        raise CaptureError("無法對目前的視窗送出複製指令。")
    if not wait(lambda: api.sequence() != before, copy_timeout):
        # Nothing was copied. Whatever is on the clipboard is old, so never use it.
        raise CaptureError(
            "沒有偵測到選取的文字。請先反白文字再按快速鍵。\n"
            "（以系統管理員身分執行的程式，或禁止複製的內容，無法擷取。）")

    text, seen = None, api.sequence()
    deadline, quiet_since = api.now() + copy_timeout, api.now()
    while api.now() < deadline:
        current = api.sequence()
        if current != seen:  # some programs write the clipboard in several steps
            seen, quiet_since = current, api.now()
        elif api.now() - quiet_since >= settle:
            try:
                text = api.read_text()
            except OSError:
                text = None
            if text is not None and api.sequence() == seen:
                break
            if text is None and api.now() - quiet_since >= 5 * settle:
                break
        api.sleep(poll)

    notice = ""
    try:
        if not api.restore(saved, seen):
            notice = "剪貼簿已被其他程式更新，因此沒有還原。"
        elif saved.lost:
            notice = "原剪貼簿有部分特殊格式無法還原。"
    except OSError:
        notice = "無法還原原本的剪貼簿內容。"
    if text is None:
        raise CaptureError("選取的內容不是文字，無法翻譯。" + ("\n" + notice if notice else ""))
    if not text.strip():
        raise CaptureError("選取的內容是空白。" + ("\n" + notice if notice else ""))
    return Captured(text, notice)
