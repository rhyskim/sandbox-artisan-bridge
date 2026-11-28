"""Tests for ui.theme.apply_ui_font -- no Tk root needed."""

from __future__ import annotations

import customtkinter as ctk
import pytest

import sandbox_bridge.ui.theme as theme_module


@pytest.mark.parametrize(
    ("platform", "expected"),
    [("win32", theme_module.WINDOWS_UI_FONT), ("darwin", "OriginalFont")],
)
def test_apply_ui_font_only_overrides_on_windows(monkeypatch, platform, expected):
    monkeypatch.setitem(ctk.ThemeManager.theme["CTkFont"], "family", "OriginalFont")
    monkeypatch.setattr(theme_module.sys, "platform", platform)

    theme_module.apply_ui_font()

    assert ctk.ThemeManager.theme["CTkFont"]["family"] == expected
