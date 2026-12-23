"""A small, non-blocking popup window for safety-relevant alerts.

M-notice-popup (2026-09-01, plan.md): `status_panel`'s quiet
notice_label/error_label text is easy to miss for a non-developer user
who isn't staring at the bridge window -- especially for the "zombie
link" mitigations (cooling may not have actually started; a command may
not have reached the roaster), where the whole point is that the user
needs to go check the physical roaster, not the GUI. This module exists
so those specific alerts get an actual pop-up window instead.

Deliberately NOT modal: this never calls `grab_set()`. The user needs to
walk over to the roaster and listen/look, not stay pinned to this
dialog -- forcing them to dismiss it first would work against that.
`attributes("-topmost", True)` keeps it visible without blocking
anything.
"""

from __future__ import annotations

import customtkinter as ctk

from sandbox_bridge.ui.theme import apply_window_icon


class NoticePopup(ctk.CTkToplevel):
    def __init__(self, master, title: str, message: str, ok_text: str) -> None:
        super().__init__(master)
        # Stored plainly (not just rendered into the label) so callers/tests
        # can assert on exactly what this popup is showing without having
        # to walk the Tk widget tree to find the label again.
        self.title_text = title
        self.message = message
        self.title(title)
        apply_window_icon(self)
        self.after(300, self._reapply_icon)
        self.resizable(False, False)
        try:
            self.attributes("-topmost", True)
        except Exception:
            pass  # not fatal on platforms without this attribute (mirrors ui/tooltip.py)

        ctk.CTkLabel(self, text=message, wraplength=380, justify="left").pack(
            padx=20, pady=(20, 10)
        )
        ctk.CTkButton(self, text=ok_text, command=self.destroy).pack(pady=(0, 16))

    def _reapply_icon(self) -> None:
        if self.winfo_exists():
            apply_window_icon(self)

    def dismiss_if_open(self) -> None:
        """Close this popup if it's still open; a no-op if the user
        already dismissed it themselves (or it was already destroyed).

        `winfo_exists()` on an already-destroyed Tk widget returns False
        rather than raising, so this is safe to call unconditionally --
        callers never need to know whether the user beat them to closing
        it.
        """
        if self.winfo_exists():
            self.destroy()
