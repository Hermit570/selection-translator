"""Settings, stored next to the program. API keys are never stored here."""
import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from .engines import DEFAULT_CLAUDE_MODEL, ENGINES, LANGUAGES
from .hotkey import parse_hotkey

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "settings.json"


@dataclass
class Settings:
    engine: str = "google"
    target_language: str = "zh-TW"
    hotkey: str = "Ctrl+Alt+T"
    claude_model: str = DEFAULT_CLAUDE_MODEL


def settings_path():
    return Path(os.environ.get("SELECTION_TRANSLATOR_CONFIG") or DEFAULT_PATH)


def load(path=None):
    """Read settings; any missing or invalid value falls back to its default."""
    settings = Settings()
    try:
        data = json.loads(Path(path or settings_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return settings
    if not isinstance(data, dict):
        return settings
    for f in fields(Settings):
        value = data.get(f.name)
        if isinstance(value, str) and value.strip():
            setattr(settings, f.name, value.strip())
    if settings.engine not in ENGINES:
        settings.engine = Settings.engine
    if settings.target_language not in LANGUAGES:
        settings.target_language = Settings.target_language
    try:
        parse_hotkey(settings.hotkey)
    except ValueError:
        settings.hotkey = Settings.hotkey
    return settings


def save(settings, path=None):
    path = Path(path or settings_path())
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(asdict(settings), ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)
