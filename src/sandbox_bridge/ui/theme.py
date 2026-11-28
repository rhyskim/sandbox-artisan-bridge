"""Appearance helpers: light/dark mode and the app-wide UI font.

A thin wrapper around customtkinter's global appearance settings so
main_window.py and settings_panel.py don't need to import customtkinter
just to flip the theme, and so the "dark"/"light" string used in
config/settings.py stays the single source of truth for theme naming.
"""

from __future__ import annotations

import sys

import customtkinter as ctk

DARK = "dark"
LIGHT = "light"

# Ships with Windows and covers both Hangul and Latin.
WINDOWS_UI_FONT = "Malgun Gothic"


def apply_theme(theme: str) -> None:
    ctk.set_appearance_mode(DARK if theme == DARK else LIGHT)


def apply_ui_font() -> None:
    """Replace customtkinter's default font on Windows.

    The default (Roboto) has no Hangul glyphs, so Tk picks a substitute
    per machine for every Korean character. A user reported an extremely
    heavy, unreadable substitute (images/bug_1.png); other machines get
    Gulim. Must run before any widget is created, because CTkFont reads
    the family at construction time. Other platforms keep the default.
    """
    if sys.platform == "win32":
        ctk.ThemeManager.theme["CTkFont"]["family"] = WINDOWS_UI_FONT
