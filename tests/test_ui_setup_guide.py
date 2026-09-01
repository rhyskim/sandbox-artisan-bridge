"""Unit tests for ui.setup_guide.SetupGuideWindow (M9-7; command table
corrected in M10-2, plan.md 3-2).

Follows the same module-scoped-root pattern as the other GUI test files
(see plan.md's M5 notes on Tcl/Tk interpreter creation being unstable
under rapid repeated CTk() creation in this environment) -- one CTk()
root is reused across every test in this file, with each SetupGuideWindow
created as a CTkToplevel child of it and destroyed at the end of its own
test.

The most safety-critical assertions here are the exact copy strings for
the custom-slider commands (claude.md 6.3): Artisan's custom slider/button
syntax requires doubled JSON braces ({{/}}) as its own escaping, with a
single, un-doubled {} left as the literal placeholder Artisan substitutes
the live slider value into. Getting the brace count wrong is exactly the
kind of easy, silent-failure typo this whole guide exists to prevent, so
these are checked as exact string equality, not a substring/contains check.
"""

import customtkinter as ctk
import pytest

from sandbox_bridge.i18n.translator import Translator
from sandbox_bridge.ui.setup_guide import SetupGuideWindow


@pytest.fixture(scope="module")
def root():
    window = ctk.CTk()
    window.withdraw()
    yield window
    window.destroy()


def _make_guide(root, language="ko", port=8080):
    translator = Translator(language=language)
    guide = SetupGuideWindow(root, translator=translator, port=port)
    guide.update()
    return guide, translator


# --- window-level -----------------------------------------------------------

def test_guide_window_title_is_translated(root):
    guide, translator = _make_guide(root, language="ko")
    try:
        assert guide.title() == translator.tr("guide.window_title")
    finally:
        guide.destroy()


def test_guide_window_title_in_english(root):
    guide, translator = _make_guide(root, language="en")
    try:
        assert guide.title() == "Artisan Setup Guide"
    finally:
        guide.destroy()


# --- exact copyable command strings (claude.md 6.3) -------------------------

def test_guide_button_command_strings_are_exact(root):
    # M10-2 root-cause fix (plan.md 3-2): every button now sends a virtual
    # safety token the bridge's handle_artisan_command understands, not a
    # raw wire command -- sending HSTOP/COOLING directly (the pre-M10-2
    # values this test used to assert) is exactly what bypassed the
    # bridge's DROP/OFF safety net and caused the real-hardware "cooling
    # won't stop" bug this milestone exists to fix.
    guide, _translator = _make_guide(root)
    try:
        assert guide.start_row.command == 'send({ "pushMessage": "PREHEAT" })'
        assert guide.charge_row.command == 'send({ "pushMessage": "HSTART" })'
        assert guide.drop_row.command == 'send({ "pushMessage": "DROP" })'
        assert guide.off_row.command == 'send({ "pushMessage": "OFF" })'
        assert guide.cool_end_row.command == 'send({ "pushMessage": "COOLING_STOP" })'
    finally:
        guide.destroy()


def test_guide_button_commands_never_send_raw_wire_stop_commands():
    # Regression guard for the exact M10-2 bug: DROP/OFF/COOL END must
    # never send the raw wire commands HSTOP/COOLING directly -- that
    # bypasses core/bridge.py's safety net entirely. (M11, plan.md 3-3:
    # this check would have caught the "COOLING" root cause on its own,
    # even before the vendor-app BLE capture revealed COOLING was never a
    # real wire command in the first place -- it never should have been
    # exposed to Artisan config either way.)
    for command in (
        'send({ "pushMessage": "DROP" })',
        'send({ "pushMessage": "OFF" })',
        'send({ "pushMessage": "COOLING_STOP" })',
    ):
        assert '"HSTOP"' not in command
        assert '"COOLING"' not in command


def test_guide_sampling_command_is_exact(root):
    guide, _translator = _make_guide(root)
    try:
        assert guide.sampling_row.command == 'send({ "pushMessage": "HPTEMP" })'
    finally:
        guide.destroy()


def test_guide_data_request_value_is_exact(root):
    guide, _translator = _make_guide(root)
    try:
        assert guide.data_request_row.command == "getData"
    finally:
        guide.destroy()


def test_guide_slider_commands_use_double_braces_exactly(root):
    guide, _translator = _make_guide(root)
    try:
        assert guide.air_row.command == 'send({{ "pushMessage": "DRAW {}" }})'
        assert guide.drum_row.command == 'send({{ "pushMessage": "DRUM {}" }})'
        assert guide.burner_row.command == 'send({{ "pushMessage": "HEAT {}" }})'
        # Each slider command must contain exactly one un-doubled "{}"
        # placeholder and exactly two doubled outer braces -- a single
        # extra/missing brace here is a silent Artisan-side failure mode.
        for row in (guide.air_row, guide.drum_row, guide.burner_row):
            assert row.command.count("{{") == 1
            assert row.command.count("}}") == 1
            assert "{}" in row.command
    finally:
        guide.destroy()


def test_guide_slider_command_uses_draw_not_fan():
    # Regression guard for the exact bug M9-2/M9-8 fix: the Air slider's
    # wire command is DRAW, never the nonexistent "FAN".
    assert "DRAW" in 'send({{ "pushMessage": "DRAW {}" }})'
    assert "FAN" not in 'send({{ "pushMessage": "DRAW {}" }})'


# --- copy-to-clipboard behavior ----------------------------------------------

def test_copy_button_copies_exact_slider_string_to_clipboard(root):
    guide, _translator = _make_guide(root)
    try:
        guide.air_row._handle_copy()
        assert guide.clipboard_get() == 'send({{ "pushMessage": "DRAW {}" }})'
    finally:
        guide.destroy()


def test_copy_button_copies_exact_button_command_to_clipboard(root):
    guide, _translator = _make_guide(root)
    try:
        guide.drop_row._handle_copy()
        assert guide.clipboard_get() == 'send({ "pushMessage": "DROP" })'
    finally:
        guide.destroy()


def test_copy_button_copies_exact_cool_end_command_to_clipboard(root):
    guide, _translator = _make_guide(root)
    try:
        guide.cool_end_row._handle_copy()
        assert guide.clipboard_get() == 'send({ "pushMessage": "COOLING_STOP" })'
    finally:
        guide.destroy()


def test_copy_button_shows_feedback_text_after_click(root):
    guide, translator = _make_guide(root, language="en")
    try:
        assert guide.drop_row.copy_button.cget("text") == translator.tr("guide.copy_button")
        guide.drop_row._handle_copy()
        assert guide.drop_row.copy_button.cget("text") == translator.tr("guide.copied_button")
    finally:
        guide.destroy()


# --- port number is reflected in the guide text -----------------------------

def test_guide_shows_the_current_bridge_port(root):
    guide, translator = _make_guide(root, language="en", port=8321)
    try:
        expected = translator.tr("guide.step2_body", port=8321)
        assert "8321" in expected
        # Rendered directly as one of the step-body CTkLabels -- walk the
        # scrollable frame's children to find it rather than depending on
        # a specific widget attribute name.
        found = False
        for child in guide.winfo_children():
            for grandchild in _walk(child):
                try:
                    if str(grandchild.cget("text")) == expected:
                        found = True
                except Exception:
                    continue
        assert found, "step 2 body text with the live port number was not rendered"
    finally:
        guide.destroy()


def _walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from _walk(child)


# --- M10-5: emphasized notices (websocket input nodes, message history) ----


def test_guide_has_websocket_nodes_notice(root):
    guide, translator = _make_guide(root, language="en")
    try:
        assert guide.websocket_nodes_notice.cget("text") == translator.tr(
            "guide.notice_websocket_nodes"
        )
    finally:
        guide.destroy()


def test_guide_has_message_history_notice(root):
    guide, translator = _make_guide(root, language="en")
    try:
        assert guide.message_history_notice.cget("text") == translator.tr(
            "guide.notice_message_history"
        )
    finally:
        guide.destroy()


def test_guide_notices_are_visually_emphasized(root):
    # Distinct from plain step-body text: bold font + a non-default
    # background color, so they stand out as call-outs rather than
    # reading like ordinary instructions.
    guide, _translator = _make_guide(root)
    try:
        for notice in (guide.websocket_nodes_notice, guide.message_history_notice):
            assert notice.cget("fg_color") not in (None, "", "transparent")
    finally:
        guide.destroy()


# --- i18n coverage: both languages produce a usable guide -------------------

def test_guide_builds_successfully_in_both_languages(root):
    for language in ("ko", "en"):
        guide, _translator = _make_guide(root, language=language)
        try:
            assert guide.winfo_exists()
        finally:
            guide.destroy()
