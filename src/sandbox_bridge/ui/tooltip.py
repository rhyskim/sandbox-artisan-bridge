"""Lightweight hover tooltip for customtkinter widgets.

Bound purely through Tk's <Enter>/<Leave> events -- there is no blocking
wait anywhere in this module. Showing the tooltip after a short hover
delay (and cancelling that if the mouse leaves first) is scheduled via
the widget's own `after()`, which is customtkinter/Tk's normal
non-blocking timer mechanism, so the main event loop never stalls while
a tooltip is pending or visible.
"""

from __future__ import annotations

from typing import Optional

import customtkinter as ctk

_SHOW_DELAY_MS = 400


class Tooltip:
    """Attach a hover tooltip showing `text` to `widget`.

    Usage:
        help_icon = ctk.CTkLabel(parent, text="(?)")
        tooltip = Tooltip(help_icon, text="...")
        ...
        tooltip.update_text(new_text)  # call on language switch
    """

    def __init__(self, widget: ctk.CTkBaseClass, text: str) -> None:
        self.widget = widget
        self.text = text
        self._window: Optional[ctk.CTkToplevel] = None
        self._pending_after_id: Optional[str] = None

        widget.bind("<Enter>", self._on_enter)
        widget.bind("<Leave>", self._on_leave)
        # Destroying the widget while a tooltip timer is pending would
        # otherwise leak an `after` callback referencing a dead widget.
        widget.bind("<Destroy>", self._on_leave, add="+")

    def update_text(self, text: str) -> None:
        """Update the tooltip's text (e.g. after a language switch).

        If the tooltip happens to be visible right now, it's rebuilt
        immediately so the user never sees stale-language text.
        """
        self.text = text
        if self._window is not None:
            self._hide()
            self._show()

    def _on_enter(self, _event=None) -> None:
        self._cancel_pending()
        self._pending_after_id = self.widget.after(_SHOW_DELAY_MS, self._show)

    def _on_leave(self, _event=None) -> None:
        self._cancel_pending()
        self._hide()

    def _cancel_pending(self) -> None:
        if self._pending_after_id is not None:
            try:
                self.widget.after_cancel(self._pending_after_id)
            except Exception:
                pass
            self._pending_after_id = None

    def _show(self) -> None:
        self._pending_after_id = None
        if self._window is not None:
            return
        try:
            x = self.widget.winfo_rootx() + self.widget.winfo_width() + 8
            y = self.widget.winfo_rooty()
        except Exception:
            return  # widget already gone

        window = ctk.CTkToplevel(self.widget)
        window.wm_overrideredirect(True)
        window.wm_geometry(f"+{x}+{y}")
        try:
            window.attributes("-topmost", True)
        except Exception:
            pass  # not fatal on platforms without this attribute

        ctk.CTkLabel(
            window,
            text=self.text,
            fg_color=("#F2F2F2", "#2B2B2B"),
            text_color=("#101010", "#EAEAEA"),
            corner_radius=6,
            wraplength=260,
        ).pack(padx=10, pady=6)

        self._window = window

    def _hide(self) -> None:
        if self._window is not None:
            self._window.destroy()
            self._window = None
