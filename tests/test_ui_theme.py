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


class _FakeWindow:
    def __init__(self, exc=None):
        self.calls = []
        self._exc = exc

    def iconbitmap(self, path):
        self.calls.append(path)
        if self._exc is not None:
            raise self._exc


def test_apply_window_icon_sets_existing_ico():
    window = _FakeWindow()
    theme_module.apply_window_icon(window)
    assert len(window.calls) == 1
    assert window.calls[0].endswith("roastlink.ico")


def test_apply_window_icon_swallows_tcl_error():
    import tkinter

    theme_module.apply_window_icon(_FakeWindow(exc=tkinter.TclError("bad")))


def test_apply_window_icon_missing_file_is_silent(monkeypatch, tmp_path):
    monkeypatch.setattr(theme_module, "bundled_root", lambda: tmp_path)
    window = _FakeWindow()
    theme_module.apply_window_icon(window)
    assert window.calls == []


def test_icon_asset_exists_and_build_spec_references_it():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    assert (root / "assets" / "icons" / "roastlink.ico").is_file()
    spec = (root / "build.spec").read_text(encoding="utf-8")
    assert "roastlink.ico" in spec
    assert "icon=None" not in spec
