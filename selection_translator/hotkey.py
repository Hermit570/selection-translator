"""Hotkey names <-> Win32 modifier and virtual-key codes."""

_MODIFIERS = {"alt": (1, "Alt"), "ctrl": (2, "Ctrl"), "control": (2, "Ctrl"),
              "shift": (4, "Shift"), "win": (8, "Win")}
_KEYS = {"SPACE": 0x20, "INSERT": 0x2D, "HOME": 0x24, "END": 0x23,
         "PAGEUP": 0x21, "PAGEDOWN": 0x22, "PAUSE": 0x13}
_KEYS.update({f"F{i}": 0x6F + i for i in range(1, 25)})
_KEYS.update({c: ord(c) for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"})


def parse_hotkey(text):
    """'Ctrl+Alt+T' -> (modifiers, virtual key). Raises ValueError with a user message."""
    mods, key = 0, None
    for part in (p.strip() for p in text.split("+")):
        if part.lower() in _MODIFIERS:
            mods |= _MODIFIERS[part.lower()][0]
        elif part.upper() in _KEYS and key is None:
            key = part.upper()
        else:
            raise ValueError(f"無法辨識快速鍵「{text}」。範例：Ctrl+Alt+T、Ctrl+Shift+F9。")
    if key is None:
        raise ValueError("快速鍵必須包含一個一般按鍵，例如 Ctrl+Alt+T。")
    is_function_key = key[0] == "F" and len(key) > 1
    if not is_function_key and not mods & (1 | 2 | 8):
        raise ValueError("快速鍵必須包含 Ctrl、Alt 或 Win，否則會影響一般打字。")
    if mods == 2 and key in ("C", "INSERT"):
        raise ValueError("這個組合是「複製」本身，不能當作快速鍵。")
    return mods, _KEYS[key]


def canonical(text):
    mods, vk = parse_hotkey(text)
    names = [n for bit, n in ((2, "Ctrl"), (1, "Alt"), (4, "Shift"), (8, "Win")) if mods & bit]
    key = next(k for k, v in _KEYS.items() if v == vk)
    return "+".join(names + [key if len(key) <= 3 else key.capitalize()])
