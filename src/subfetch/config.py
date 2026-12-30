"""Configuration and language helpers for SubFetch."""

from __future__ import annotations

import json
import os
from dataclasses import asdict
from pathlib import Path

from babelfish import Language

from subfetch.models import AppConfig

COMMON_LANGUAGES: list[tuple[str, str]] = [
    ("en", "English"),
    ("hi", "Hindi"),
    ("es", "Spanish"),
    ("fr", "French"),
    ("de", "German"),
    ("it", "Italian"),
    ("pt", "Portuguese"),
    ("pt-br", "Portuguese (Brazil)"),
    ("ja", "Japanese"),
    ("ko", "Korean"),
    ("zh", "Chinese"),
    ("ar", "Arabic"),
    ("ru", "Russian"),
    ("nl", "Dutch"),
    ("tr", "Turkish"),
    ("pl", "Polish"),
    ("sv", "Swedish"),
    ("no", "Norwegian"),
    ("da", "Danish"),
    ("fi", "Finnish"),
    ("id", "Indonesian"),
    ("vi", "Vietnamese"),
    ("th", "Thai"),
    ("ta", "Tamil"),
    ("te", "Telugu"),
    ("ml", "Malayalam"),
    ("bn", "Bengali"),
    ("ur", "Urdu"),
    ("fa", "Persian"),
    ("el", "Greek"),
    ("he", "Hebrew"),
    ("cs", "Czech"),
    ("ro", "Romanian"),
    ("hu", "Hungarian"),
    ("uk", "Ukrainian"),
]

_LANG_MAP = {code: name for code, name in COMMON_LANGUAGES}


def get_config_path() -> Path:
    """Return the path to the persistent JSON config file."""
    override = os.environ.get("SUBFETCH_CONFIG")
    if override:
        return Path(override)
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "SubFetch" / "config.json"
    return Path.home() / ".config" / "subfetch" / "config.json"


def load_config() -> AppConfig:
    """Load config from disk, returning defaults if missing or invalid."""
    path = get_config_path()
    if not path.exists():
        return AppConfig()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return AppConfig()

    defaults = AppConfig()
    return AppConfig(
        languages=list(raw.get("languages") or defaults.languages),
        naming_mode=str(raw.get("naming_mode") or defaults.naming_mode),
        skip_existing=bool(raw.get("skip_existing", defaults.skip_existing)),
        backup_existing=bool(raw.get("backup_existing", defaults.backup_existing)),
        download_all_languages=bool(raw.get("download_all_languages", defaults.download_all_languages)),
        hearing_impaired=str(raw.get("hearing_impaired") or defaults.hearing_impaired),
        prefer_embedded=bool(raw.get("prefer_embedded", defaults.prefer_embedded)),
        enabled_providers=list(raw.get("enabled_providers") or defaults.enabled_providers),
        opensubtitles_api_key=str(raw.get("opensubtitles_api_key") or ""),
        opensubtitles_username=str(raw.get("opensubtitles_username") or ""),
        opensubtitles_password=str(raw.get("opensubtitles_password") or ""),
        subdl_api_key=str(raw.get("subdl_api_key") or ""),
    )


def save_config(config: AppConfig) -> Path:
    """Persist configuration to disk."""
    path = get_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(config), indent=2), encoding="utf-8")
    return path


def normalize_lang_code(code: str) -> str:
    """Normalize a 2-letter or 3-letter language code to lowercase ISO 639-1 where possible."""
    cleaned = (code or "").strip().lower().replace("_", "-")
    if not cleaned:
        return "en"
    if cleaned in _LANG_MAP:
        return cleaned
    if cleaned in {"und", "unknown"}:
        return "und"
    # Handle tags like en-us, zh-cn, pt-br
    if "-" in cleaned:
        base = cleaned.split("-", 1)[0]
        if cleaned == "pt-br":
            return "pt-br"
        cleaned = base
    try:
        if len(cleaned) == 2:
            lang = Language.fromalpha2(cleaned)
            return lang.alpha2 or cleaned
        if len(cleaned) == 3:
            try:
                lang = Language.fromalpha3b(cleaned)
            except Exception:
                lang = Language.fromalpha3t(cleaned)
            return lang.alpha2 or cleaned
    except Exception:
        pass
    return cleaned


def to_babelfish_language(code: str) -> Language:
    """Convert an ISO language string into a babelfish Language object."""
    norm = normalize_lang_code(code)
    if norm == "pt-br":
        return Language("por", "BR")
    try:
        if len(norm) == 2:
            return Language.fromalpha2(norm)
        if len(norm) == 3:
            return Language(norm)
    except Exception:
        pass
    return Language("eng")


def to_alpha3(code: str) -> str:
    """Convert a language code to ISO 639-2/B 3-letter code (e.g., en -> eng)."""
    norm = normalize_lang_code(code)
    if norm == "und":
        return "und"
    try:
        lang = to_babelfish_language(norm)
        return lang.alpha3b or lang.alpha3
    except Exception:
        return norm


def language_display_name(code: str) -> str:
    """Return a human-readable language name."""
    norm = normalize_lang_code(code)
    if norm in _LANG_MAP:
        return _LANG_MAP[norm]
    if norm == "und":
        return "Unknown"
    try:
        return to_babelfish_language(norm).name
    except Exception:
        return norm.upper()
