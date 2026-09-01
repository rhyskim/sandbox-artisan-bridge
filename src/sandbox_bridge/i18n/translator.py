"""Language selection and lookup for UI strings.

Usage:
    from sandbox_bridge.i18n.translator import Translator

    translator = Translator(language="ko")
    translator.tr("device.scan_button")          # -> "기기 검색"
    translator.tr("status.server_running", port=8080)

Widgets that must live-update on language switch should register a
callback via on_change(); main_window.py wires this up so that toggling
the language in settings_panel immediately re-renders visible labels.
"""

from __future__ import annotations

from typing import Callable

from sandbox_bridge.i18n import en, ko

_LANGUAGES = {
    "ko": ko.STRINGS,
    "en": en.STRINGS,
}

DEFAULT_LANGUAGE = "ko"


class Translator:
    def __init__(self, language: str = DEFAULT_LANGUAGE) -> None:
        if language not in _LANGUAGES:
            raise ValueError(f"Unsupported language: {language!r}")
        self._language = language
        self._listeners: list[Callable[[str], None]] = []

    @property
    def language(self) -> str:
        return self._language

    def available_languages(self) -> list[str]:
        return list(_LANGUAGES.keys())

    def set_language(self, language: str) -> None:
        if language not in _LANGUAGES:
            raise ValueError(f"Unsupported language: {language!r}")
        self._language = language
        for listener in self._listeners:
            listener(language)

    def on_change(self, callback: Callable[[str], None]) -> None:
        """Register a callback invoked with the new language code on switch."""
        self._listeners.append(callback)

    def tr(self, key: str, **kwargs: object) -> str:
        """Look up `key` in the active language, formatting with kwargs."""
        strings = _LANGUAGES[self._language]
        try:
            template = strings[key]
        except KeyError:
            # Fail loudly but not fatally: surface the missing key rather
            # than crashing the GUI, so a translation gap doesn't take
            # down roasting mid-session.
            return f"[[{key}]]"
        return template.format(**kwargs) if kwargs else template


def bilingual(key: str, **kwargs: object) -> str:
    """Render `key` in BOTH Korean and English, joined by " | ".

    For backend/log messages (core/*) that a developer or support person
    reads in the console/log file regardless of whatever language the GUI
    happens to be displaying right now -- unlike Translator.tr, which
    reflects one single active language for on-screen widgets, this
    always shows both so the log is readable no matter who's looking at
    it. Missing keys render as "[[key]]" in both slots, same failure mode
    as Translator.tr.
    """
    parts = []
    for strings in (ko.STRINGS, en.STRINGS):
        template = strings.get(key, f"[[{key}]]")
        parts.append(template.format(**kwargs) if kwargs else template)
    return " | ".join(parts)
