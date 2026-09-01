"""Unit tests for ui.settings_panel.SettingsPanel.

Covers this turn's review-board requirements: the autoconnect toggle
(default state from Settings, callback wiring), the "(?)" help icon
placed beside it, its hover tooltip showing the translated help text,
and that everything stays correct across a live language switch.
"""

import time

import customtkinter as ctk
import pytest

from sandbox_bridge.config.settings import Settings
from sandbox_bridge.i18n.translator import Translator
from sandbox_bridge.ui.settings_panel import SettingsPanel


@pytest.fixture(scope="module")
def root():
    # Module-scoped for the same reason as test_ui_tooltip.py: creating a
    # fresh Tcl/Tk interpreter per test proved unstable under repeated
    # rapid create/destroy in this environment.
    window = ctk.CTk()
    window.withdraw()
    yield window
    window.destroy()


def _pump(widget, seconds: float = 0.6, step: float = 0.02) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        widget.update()
        time.sleep(step)


def _make_panel(root, settings=None):
    settings = settings or Settings()
    translator = Translator(language=settings.language)
    calls = {"language": [], "theme": [], "autoconnect": [], "preheat_target": [], "cooling_auto_stop": []}
    panel = SettingsPanel(
        root,
        translator=translator,
        settings=settings,
        on_language_change=lambda v: calls["language"].append(v),
        on_theme_change=lambda v: calls["theme"].append(v),
        on_autoconnect_toggle=lambda v: calls["autoconnect"].append(v),
        on_preheat_target_change=lambda v: calls["preheat_target"].append(v),
        on_cooling_auto_stop_change=lambda v: calls["cooling_auto_stop"].append(v),
    )
    panel.pack()
    root.update()
    return panel, translator, calls


def _set_entry_text(entry, text: str) -> None:
    entry.delete(0, "end")
    entry.insert(0, text)


# --- autoconnect toggle: default state + persistence callback --------------

def test_autoconnect_switch_reflects_initial_settings_true(root):
    panel, _translator, _calls = _make_panel(root, Settings(autoconnect_enabled=True))
    assert bool(panel.autoconnect_switch.get()) is True


def test_autoconnect_switch_reflects_initial_settings_false(root):
    panel, _translator, _calls = _make_panel(root, Settings(autoconnect_enabled=False))
    assert bool(panel.autoconnect_switch.get()) is False


def test_toggling_autoconnect_switch_invokes_callback_with_new_value(root):
    panel, _translator, calls = _make_panel(root, Settings(autoconnect_enabled=True))

    panel.autoconnect_switch.deselect()
    panel._handle_autoconnect_toggled()
    assert calls["autoconnect"] == [False]

    panel.autoconnect_switch.select()
    panel._handle_autoconnect_toggled()
    assert calls["autoconnect"] == [False, True]


# --- circular "?" help icon placement + tooltip -----------------------------

def test_help_icon_sits_next_to_autoconnect_switch(root):
    panel, _translator, _calls = _make_panel(root)
    assert panel.help_icon.cget("text") == "?"
    assert panel.help_icon.grid_info()["row"] == panel.autoconnect_switch.grid_info()["row"]


def test_help_icon_is_a_true_circle(root):
    panel, _translator, _calls = _make_panel(root)
    width = panel.help_icon.cget("width")
    height = panel.help_icon.cget("height")
    corner_radius = panel.help_icon.cget("corner_radius")
    assert width == height, "help icon must be square to render as a circle"
    assert corner_radius == width // 2, "corner_radius must be half the size for a full circle"


def test_help_icon_has_no_click_command(root):
    panel, _translator, _calls = _make_panel(root)
    # Purely a hover affordance -- clicking it must do nothing.
    assert panel.help_icon.cget("command") is None


def test_help_icon_tooltip_shows_korean_help_text_on_hover(root):
    panel, translator, _calls = _make_panel(root, Settings(language="ko"))

    panel.autoconnect_tooltip._on_enter()
    _pump(root)
    shown = panel.autoconnect_tooltip._window.winfo_children()[0].cget("text")

    assert shown == translator.tr("settings.autoconnect_help")
    assert "샌드박스" in shown and "자동으로 검색" in shown

    panel.autoconnect_tooltip._on_leave()
    root.update()
    assert panel.autoconnect_tooltip._window is None


def test_help_icon_tooltip_shows_english_help_text_on_hover(root):
    panel, translator, _calls = _make_panel(root, Settings(language="en"))

    panel.autoconnect_tooltip._on_enter()
    _pump(root)
    shown = panel.autoconnect_tooltip._window.winfo_children()[0].cget("text")

    assert shown == translator.tr("settings.autoconnect_help")
    assert "Sandbox roaster" in shown and "upon startup" in shown

    panel.autoconnect_tooltip._on_leave()


# --- i18n live switching -----------------------------------------------------

def test_language_switch_updates_tooltip_text_immediately(root):
    panel, translator, _calls = _make_panel(root, Settings(language="ko"))
    translator.set_language("en")
    assert panel.autoconnect_tooltip.text == translator.tr("settings.autoconnect_help")
    assert "Sandbox roaster" in panel.autoconnect_tooltip.text


def test_language_switch_updates_visible_labels(root):
    panel, translator, _calls = _make_panel(root, Settings(language="ko"))
    translator.set_language("en")
    assert panel.title_label.cget("text") == "Settings"
    assert panel.autoconnect_switch.cget("text") == "Enable Auto-Connect"


def test_theme_selection_survives_a_language_switch(root):
    panel, translator, _calls = _make_panel(root, Settings(language="ko", theme="dark"))
    translator.set_language("en")
    # Must still read as "Dark" (translated), not silently reset to Light
    # just because the dropdown's option labels were re-translated.
    assert panel.theme_menu.get() == "Dark"


def test_theme_dropdown_selection_invokes_callback(root):
    panel, translator, calls = _make_panel(root, Settings(theme="light"))
    panel._handle_theme_selected(translator.tr("settings.theme_dark"))
    assert calls["theme"] == ["dark"]


# --- M10-1: preheat target / cooling auto-stop numeric entries -------------


def test_preheat_target_entry_shows_initial_settings_value(root):
    panel, _translator, _calls = _make_panel(root, Settings(preheat_target_c=180))
    assert panel.preheat_target_entry.get() == "180"


def test_cooling_auto_stop_entry_shows_initial_settings_value(root):
    panel, _translator, _calls = _make_panel(root, Settings(cooling_auto_stop_c=45))
    assert panel.cooling_auto_stop_entry.get() == "45"


def test_preheat_target_entry_commits_valid_value_on_return(root):
    panel, _translator, calls = _make_panel(root, Settings(preheat_target_c=170))
    _set_entry_text(panel.preheat_target_entry, "190")
    panel._handle_preheat_target_commit()
    assert calls["preheat_target"] == [190]
    assert panel.preheat_target_entry.get() == "190"


def test_cooling_auto_stop_entry_commits_valid_value_on_return(root):
    panel, _translator, calls = _make_panel(root, Settings(cooling_auto_stop_c=50))
    _set_entry_text(panel.cooling_auto_stop_entry, "40")
    panel._handle_cooling_auto_stop_commit()
    assert calls["cooling_auto_stop"] == [40]
    assert panel.cooling_auto_stop_entry.get() == "40"


def test_preheat_target_entry_unchanged_value_does_not_invoke_callback(root):
    panel, _translator, calls = _make_panel(root, Settings(preheat_target_c=170))
    _set_entry_text(panel.preheat_target_entry, "170")
    panel._handle_preheat_target_commit()
    assert calls["preheat_target"] == []


def test_preheat_target_entry_non_numeric_input_silently_reverts(root):
    panel, _translator, calls = _make_panel(root, Settings(preheat_target_c=170))
    _set_entry_text(panel.preheat_target_entry, "abc")
    panel._handle_preheat_target_commit()  # must not raise
    assert panel.preheat_target_entry.get() == "170"
    assert calls["preheat_target"] == []


def test_preheat_target_entry_out_of_range_silently_reverts(root):
    panel, _translator, calls = _make_panel(root, Settings(preheat_target_c=170))
    _set_entry_text(panel.preheat_target_entry, "9999")
    panel._handle_preheat_target_commit()
    assert panel.preheat_target_entry.get() == "170"
    assert calls["preheat_target"] == []

    _set_entry_text(panel.preheat_target_entry, "1")
    panel._handle_preheat_target_commit()
    assert panel.preheat_target_entry.get() == "170"
    assert calls["preheat_target"] == []


def test_cooling_auto_stop_entry_out_of_range_silently_reverts(root):
    panel, _translator, calls = _make_panel(root, Settings(cooling_auto_stop_c=50))
    _set_entry_text(panel.cooling_auto_stop_entry, "999")
    panel._handle_cooling_auto_stop_commit()
    assert panel.cooling_auto_stop_entry.get() == "50"
    assert calls["cooling_auto_stop"] == []


def test_preheat_target_entry_has_a_focus_out_binding(root):
    # Simulating a real <FocusOut> via event_generate proved flaky in this
    # headless/withdrawn-window test environment (focus changes are not
    # reliably delivered without a real window manager) -- asserting the
    # binding itself is registered is what actually matters here; the
    # commit logic it calls into is already exercised directly by
    # test_preheat_target_entry_commits_valid_value_on_return above.
    panel, _translator, _calls = _make_panel(root, Settings(preheat_target_c=170))
    assert panel.preheat_target_entry.bind("<FocusOut>") != ""


def test_preheat_target_label_retranslates_on_language_switch(root):
    panel, translator, _calls = _make_panel(root, Settings(language="ko"))
    translator.set_language("en")
    assert panel.preheat_target_label.cget("text") == "Preheat Target (°C)"


def test_cooling_auto_stop_label_retranslates_on_language_switch(root):
    panel, translator, _calls = _make_panel(root, Settings(language="ko"))
    translator.set_language("en")
    assert panel.cooling_auto_stop_label.cget("text") == translator.tr("settings.cooling_auto_stop_label")
