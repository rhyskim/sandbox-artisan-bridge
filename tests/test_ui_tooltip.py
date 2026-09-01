"""Unit tests for ui.tooltip.Tooltip.

Verifies the hover/show/hide behavior is driven purely by <Enter>/<Leave>
bindings plus a non-blocking `after()` timer -- there is no real
sleep/blocking call anywhere in Tooltip, so these tests drive it by
pumping the real Tk event loop via `.update()` rather than mocking time.
"""

import time

import customtkinter as ctk
import pytest

from sandbox_bridge.ui.tooltip import Tooltip


@pytest.fixture(scope="module")
def root():
    # Module-scoped: creating a full Tcl/Tk interpreter per test (rather
    # than once per file) proved unstable in this environment -- rapid
    # repeated CTk() creation/teardown intermittently failed to source
    # Tcl's own library files (icons.tcl/text.tcl) under load. One root
    # reused by every test in this file avoids that churn; each test
    # still creates its own fresh child widgets under it.
    window = ctk.CTk()
    window.withdraw()  # exists for real, just not shown on screen
    yield window
    window.destroy()


def _pump(widget, seconds: float, step: float = 0.02) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        widget.update()
        time.sleep(step)


def test_tooltip_hidden_initially(root):
    label = ctk.CTkLabel(root, text="(?)")
    label.pack()
    tooltip = Tooltip(label, text="hello")
    assert tooltip._window is None


def test_tooltip_shows_after_hover_delay(root):
    label = ctk.CTkLabel(root, text="(?)")
    label.pack()
    root.update()
    tooltip = Tooltip(label, text="hello world")

    tooltip._on_enter()
    assert tooltip._window is None  # delay hasn't elapsed yet

    _pump(root, 0.6)
    assert tooltip._window is not None
    shown_text = tooltip._window.winfo_children()[0].cget("text")
    assert shown_text == "hello world"


def test_tooltip_never_shows_if_mouse_leaves_before_delay(root):
    label = ctk.CTkLabel(root, text="(?)")
    label.pack()
    root.update()
    tooltip = Tooltip(label, text="hello")

    tooltip._on_enter()
    tooltip._on_leave()
    _pump(root, 0.6)

    assert tooltip._window is None


def test_tooltip_hides_on_leave_after_shown(root):
    label = ctk.CTkLabel(root, text="(?)")
    label.pack()
    root.update()
    tooltip = Tooltip(label, text="hello")

    tooltip._on_enter()
    _pump(root, 0.6)
    assert tooltip._window is not None

    tooltip._on_leave()
    root.update()
    assert tooltip._window is None


def test_update_text_changes_subsequent_tooltip_text(root):
    label = ctk.CTkLabel(root, text="(?)")
    label.pack()
    root.update()
    tooltip = Tooltip(label, text="old text")

    tooltip.update_text("new text")
    assert tooltip.text == "new text"

    tooltip._on_enter()
    _pump(root, 0.6)
    shown_text = tooltip._window.winfo_children()[0].cget("text")
    assert shown_text == "new text"


def test_update_text_rebuilds_an_already_visible_tooltip(root):
    label = ctk.CTkLabel(root, text="(?)")
    label.pack()
    root.update()
    tooltip = Tooltip(label, text="old text")

    tooltip._on_enter()
    _pump(root, 0.6)
    assert tooltip._window is not None

    tooltip.update_text("updated while visible")
    shown_text = tooltip._window.winfo_children()[0].cget("text")
    assert shown_text == "updated while visible"
