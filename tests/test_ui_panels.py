"""Structural/behavioral tests for DevicePanel and StatusPanel, plus a
review-board "no manual roaster control widgets" sweep.

Note on the forbidden-word check: "light" is deliberately EXCLUDED from
the lowercase substring list below, because the settings panel's
legitimate "Light" theme option would otherwise false-positive (theme
naming collides with the BLE LIGHT command's English name). Instead we
separately assert no widget's *exact* text is the literal "LIGHT" wire
command token -- that catches an accidental manual light-control button
without flagging the light/dark theme selector.
"""

import customtkinter as ctk
import pytest

from sandbox_bridge.core.models import DeviceInfo
from sandbox_bridge.i18n.translator import Translator
from sandbox_bridge.ui.device_panel import DevicePanel
from sandbox_bridge.ui.status_panel import StatusPanel

_FORBIDDEN_SUBSTRINGS = ("heat", "fan", "drum", "preheat", "cooling")


@pytest.fixture(scope="module")
def root():
    # Module-scoped for the same reason as test_ui_tooltip.py: creating a
    # fresh Tcl/Tk interpreter per test proved unstable under repeated
    # rapid create/destroy in this environment.
    window = ctk.CTk()
    window.withdraw()
    yield window
    window.destroy()


def _walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from _walk(child)


def _within_ignored(widget, ignore_widgets) -> bool:
    # A CTkLabel wraps an inner raw tkinter Label as a child widget (its Tk
    # pathname is nested, e.g. ".!statuspanel.!ctklabel5.!label") -- the
    # *text* actually lives on that inner child, not on the CTkLabel Python
    # object callers pass into `ignore_text_widgets`. Matching by pathname
    # prefix (rather than object identity) makes "ignore this label" also
    # cover its own internal implementation widgets.
    path = str(widget)
    return any(path == str(iw) or path.startswith(str(iw) + ".") for iw in ignore_widgets)


def _assert_no_manual_controls(widget, *, ignore_text_widgets=()):
    """`ignore_text_widgets` (M9-6): widgets intentionally excluded from
    the forbidden-substring *text* scan -- specifically a status/error
    display label whose job is to surface a translated safety sentence
    (e.g. StatusPanel.error_label after an emergency-stop/overheat/
    Artisan-lost safety-cooling event legitimately mentions "cooling" in
    prose). The Scale/slider-class check below still applies unconditionally
    to every widget, which is this sweep's real "no manual control widgets"
    intent -- only the text-content check is ever skipped, and only for
    explicitly passed-in passive display labels, never for buttons/menus/
    switches/entries.
    """
    for w in _walk(widget):
        assert "scale" not in w.winfo_class().lower(), f"slider-like widget found: {w}"
        if _within_ignored(w, ignore_text_widgets):
            continue
        try:
            raw_text = str(w.cget("text"))
        except Exception:
            continue
        assert raw_text.strip() != "LIGHT", f"literal roaster LIGHT command exposed as widget text: {w}"
        lowered = raw_text.lower()
        for bad in _FORBIDDEN_SUBSTRINGS:
            assert bad not in lowered, f"'{bad}' found in widget text {raw_text!r} ({w})"


# --- DevicePanel -------------------------------------------------------------

def test_device_panel_has_no_manual_control_widgets(root):
    translator = Translator()
    panel = DevicePanel(
        root, translator=translator, on_scan=lambda: None, on_connect=lambda d: None, on_disconnect=lambda: None
    )
    panel.pack()
    root.update()
    _assert_no_manual_controls(panel)


def test_device_panel_set_devices_populates_menu_and_enables_connect(root):
    translator = Translator()
    panel = DevicePanel(
        root, translator=translator, on_scan=lambda: None, on_connect=lambda d: None, on_disconnect=lambda: None
    )
    panel.pack()
    devices = [DeviceInfo(address="AA:BB:CC:DD:EE:FF", name="Sandbox R1")]
    panel.set_devices(devices)
    assert panel.device_menu.get() == "Sandbox R1  [AA:BB:CC:DD:EE:FF]"
    assert panel.connect_button.cget("state") == "normal"


def test_device_panel_set_devices_empty_disables_connect(root):
    translator = Translator()
    panel = DevicePanel(
        root, translator=translator, on_scan=lambda: None, on_connect=lambda d: None, on_disconnect=lambda: None
    )
    panel.pack()
    panel.set_devices([])
    assert panel.connect_button.cget("state") == "disabled"
    assert panel.device_menu.get() == translator.tr("device.empty_list")


def test_device_panel_connect_click_invokes_callback_with_selected_device(root):
    translator = Translator()
    selected = []
    panel = DevicePanel(
        root, translator=translator, on_scan=lambda: None, on_connect=selected.append, on_disconnect=lambda: None
    )
    panel.pack()
    device = DeviceInfo(address="AA:BB:CC:DD:EE:FF", name="Sandbox R1")
    panel.set_devices([device])
    panel._handle_connect_or_disconnect()
    assert selected == [device]


def test_device_panel_connected_state_switches_to_disconnect_button(root):
    translator = Translator()
    panel = DevicePanel(
        root, translator=translator, on_scan=lambda: None, on_connect=lambda d: None, on_disconnect=lambda: None
    )
    panel.pack()
    panel.set_connected(True)
    assert panel.connect_button.cget("text") == translator.tr("device.disconnect_button")
    assert panel.scan_button.cget("state") == "disabled"


# --- StatusPanel -------------------------------------------------------------

def test_status_panel_error_label_starts_empty(root):
    # Regression test (M8): CTkLabel defaults its text to the literal
    # string "CTkLabel" when none is given at construction. error_label
    # is the one label _render() never touches on init (only
    # show_error()/clear_error() do, on demand) -- without an explicit
    # text="" at construction, the pristine window would visibly show
    # the word "CTkLabel" before any real error ever occurred. Found via
    # a screenshot of the M8 packaged build.
    translator = Translator()
    panel = StatusPanel(root, translator=translator)
    panel.pack()
    root.update()
    assert panel.error_label.cget("text") == ""


def test_status_panel_has_no_manual_control_widgets(root):
    translator = Translator()
    panel = StatusPanel(root, translator=translator)
    panel.pack()
    root.update()
    _assert_no_manual_controls(panel)


def test_status_panel_never_exposes_ror_text(root):
    translator = Translator()
    panel = StatusPanel(root, translator=translator)
    panel.pack()
    panel.update_reading(et=180, bt=165)
    for w in _walk(panel):
        try:
            text_value = str(w.cget("text"))
        except Exception:
            continue
        assert "ror" not in text_value.lower()
        assert "rate of rise" not in text_value.lower()


def test_status_panel_shows_connection_state(root):
    translator = Translator()
    panel = StatusPanel(root, translator=translator)
    panel.pack()
    panel.set_connected(True)
    assert panel.connection_indicator.cget("text") == translator.tr("status.connected")
    panel.set_connected(False)
    assert panel.connection_indicator.cget("text") == translator.tr("status.disconnected")


def test_status_panel_shows_server_running_with_port(root):
    translator = Translator()
    panel = StatusPanel(root, translator=translator)
    panel.pack()
    panel.set_server_running(True, "localhost:8080")
    assert "8080" in panel.server_indicator.cget("text")


def test_status_panel_error_message_is_shown_and_clearable(root):
    translator = Translator()
    panel = StatusPanel(root, translator=translator)
    panel.pack()
    panel.show_error("boom")
    assert panel.error_label.cget("text") == "boom"
    panel.clear_error()
    assert panel.error_label.cget("text") == ""


# --- M9-6: emergency stop button (claude.md 8.5) ----------------------------
# Deliberate exception to "no manual roaster control widgets" -- a safety
# device, not a convenience control (see StatusPanel's module docstring).

def test_status_panel_has_emergency_stop_button(root):
    translator = Translator()
    panel = StatusPanel(root, translator=translator)
    panel.pack()
    assert panel.emergency_button.cget("text") == translator.tr("status.emergency_stop_button")
    assert panel.emergency_button.winfo_class() != "Scale"


def test_status_panel_emergency_stop_button_is_reddish(root):
    translator = Translator()
    panel = StatusPanel(root, translator=translator)
    panel.pack()
    # Not asserting an exact color -- just that it isn't left at
    # customtkinter's default theme color, so it visually stands apart
    # from every other (informational, non-safety) button in the app.
    fg_color = panel.emergency_button.cget("fg_color")
    assert fg_color not in (None, "", "transparent")


def test_status_panel_emergency_stop_click_invokes_callback(root):
    calls = []
    translator = Translator()
    panel = StatusPanel(root, translator=translator, on_emergency_stop=lambda: calls.append(True))
    panel.pack()
    panel._handle_emergency_stop()
    assert calls == [True]


def test_status_panel_emergency_stop_click_without_callback_does_not_raise(root):
    translator = Translator()
    panel = StatusPanel(root, translator=translator)  # on_emergency_stop omitted
    panel.pack()
    panel._handle_emergency_stop()  # must not raise


def test_status_panel_emergency_stop_button_retranslates_on_language_switch(root):
    translator = Translator(language="ko")
    panel = StatusPanel(root, translator=translator)
    panel.pack()
    assert panel.emergency_button.cget("text") == "긴급 정지"
    translator.set_language("en")
    assert panel.emergency_button.cget("text") == "EMERGENCY STOP"


def test_status_panel_manual_control_sweep_ignores_safety_status_text(root):
    # A translated safety message (e.g. after an emergency stop or an
    # overheat guardrail trip) legitimately contains words like "cooling"
    # in prose -- that's expected, correct behavior, not a manual control
    # widget sneaking back in. Passing `ignore_text_widgets` for the
    # labels/buttons whose job is exactly this keeps the sweep's real
    # intent (no Scale widgets, no bare wire-command-labeled controls)
    # intact. M10-2's "Stop Cooling" button is the same kind of
    # intentional, named exception as the emergency stop button (a safety
    # control, not a manual roaster control) -- its English label
    # legitimately contains "cooling".
    translator = Translator(language="en")
    panel = StatusPanel(root, translator=translator)
    panel.pack()
    panel.show_error(translator.tr("error.emergency_stop_activated"))
    _assert_no_manual_controls(
        panel, ignore_text_widgets={panel.error_label, panel.stop_cooling_button}
    )
    panel.clear_error()


# --- M10-2: "Stop Cooling" button (plan.md 3-2) -----------------------------
# Same deliberate exception to "no manual roaster control widgets" as the
# emergency stop button above -- a safety control (HSTOP only, via
# RoasterBridge.stop_cooling()), not a convenience control.


def test_status_panel_has_stop_cooling_button(root):
    translator = Translator()
    panel = StatusPanel(root, translator=translator)
    panel.pack()
    assert panel.stop_cooling_button.cget("text") == translator.tr("status.stop_cooling_button")
    assert panel.stop_cooling_button.winfo_class() != "Scale"


def test_status_panel_stop_cooling_button_is_visually_distinct(root):
    translator = Translator()
    panel = StatusPanel(root, translator=translator)
    panel.pack()
    # Not the same color as the (stronger) emergency stop button, but not
    # left at the default theme color either.
    fg_color = panel.stop_cooling_button.cget("fg_color")
    assert fg_color not in (None, "", "transparent")
    assert fg_color != panel.emergency_button.cget("fg_color")


def test_status_panel_stop_cooling_click_invokes_callback(root):
    calls = []
    translator = Translator()
    panel = StatusPanel(root, translator=translator, on_stop_cooling=lambda: calls.append(True))
    panel.pack()
    panel._handle_stop_cooling()
    assert calls == [True]


def test_status_panel_stop_cooling_click_without_callback_does_not_raise(root):
    translator = Translator()
    panel = StatusPanel(root, translator=translator)  # on_stop_cooling omitted
    panel.pack()
    panel._handle_stop_cooling()  # must not raise


def test_status_panel_stop_cooling_button_retranslates_on_language_switch(root):
    translator = Translator(language="ko")
    panel = StatusPanel(root, translator=translator)
    panel.pack()
    assert panel.stop_cooling_button.cget("text") == "쿨링 정지"
    translator.set_language("en")
    assert panel.stop_cooling_button.cget("text") == "STOP COOLING"


# --- M10-1: notice label (preheat target reached / cooling finished) -------


def test_status_panel_notice_label_starts_empty(root):
    translator = Translator()
    panel = StatusPanel(root, translator=translator)
    panel.pack()
    root.update()
    assert panel.notice_label.cget("text") == ""


def test_status_panel_notice_message_is_shown_and_clearable(root):
    translator = Translator()
    panel = StatusPanel(root, translator=translator)
    panel.pack()
    panel.show_notice("preheat target reached")
    assert panel.notice_label.cget("text") == "preheat target reached"
    panel.clear_notice()
    assert panel.notice_label.cget("text") == ""


def test_status_panel_notice_label_is_distinct_from_error_label(root):
    translator = Translator()
    panel = StatusPanel(root, translator=translator)
    panel.pack()
    assert panel.notice_label is not panel.error_label
    panel.show_notice("all good")
    panel.show_error("uh oh")
    assert panel.notice_label.cget("text") == "all good"
    assert panel.error_label.cget("text") == "uh oh"
    assert panel.notice_label.cget("text_color") != panel.error_label.cget("text_color")
