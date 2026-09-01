"""Light/dark appearance mode helper.

A thin wrapper around customtkinter's global appearance-mode setter so
main_window.py and settings_panel.py don't need to import customtkinter
just to flip the theme, and so the "dark"/"light" string used in
config/settings.py stays the single source of truth for theme naming.
"""

from __future__ import annotations

import customtkinter as ctk

DARK = "dark"
LIGHT = "light"


def apply_theme(theme: str) -> None:
    ctk.set_appearance_mode(DARK if theme == DARK else LIGHT)
