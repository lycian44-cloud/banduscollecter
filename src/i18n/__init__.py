from __future__ import annotations

from src.i18n.messages import LANGUAGE_OPTIONS, STRINGS

_DEFAULT_LANG = "ko"
_current_lang = _DEFAULT_LANG


def available_languages() -> list[tuple[str, str]]:
    """Return [(code, native_label), ...] with Korean first."""
    return list(LANGUAGE_OPTIONS)


def get_language() -> str:
    return _current_lang


def set_language(lang: str) -> str:
    global _current_lang
    codes = {code for code, _ in LANGUAGE_OPTIONS}
    _current_lang = lang if lang in codes else _DEFAULT_LANG
    return _current_lang


def is_rtl(lang: str | None = None) -> bool:
    return (lang or _current_lang) == "ar"


def t(key: str, **kwargs: object) -> str:
    """Translate key for the current language; fallback en -> ko -> key."""
    entry = STRINGS.get(key) or {}
    text = entry.get(_current_lang) or entry.get("en") or entry.get("ko") or key
    if kwargs:
        try:
            return str(text).format(**kwargs)
        except Exception:
            return str(text)
    return str(text)
