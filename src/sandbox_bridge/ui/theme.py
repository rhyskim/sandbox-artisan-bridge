"""Appearance helpers: light/dark mode and the app-wide UI font.

A thin wrapper around customtkinter's global appearance settings so
main_window.py and settings_panel.py don't need to import customtkinter
just to flip the theme, and so the "dark"/"light" string used in
config/settings.py stays the single source of truth for theme naming.
"""

from __future__ import annotations

import sys

import customtkinter as ctk

from sandbox_bridge.utils.logging_setup import get_logger
from sandbox_bridge.utils.paths import bundled_root

logger = get_logger(__name__)

ICON_RELATIVE_PATH = ("assets", "icons", "roastlink.ico")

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


def apply_window_icon(window) -> None:
    """Set the RoastLink .ico on a Tk/CTk window (title bar + taskbar).

    Best-effort: a missing file or a Tk error is logged and ignored. Call it
    right after creating the window and again ~300ms later, because
    customtkinter installs its own icon at ~200ms unless one was set.
    """
    icon_path = bundled_root().joinpath(*ICON_RELATIVE_PATH)
    if not icon_path.is_file():
        logger.debug("Window icon not found at %s", icon_path)
        return
    try:
        window.iconbitmap(str(icon_path))
    except Exception as exc:  # TclError, destroyed window, non-Windows Tk...
        logger.debug("iconbitmap(%s) failed: %s", icon_path, exc)
