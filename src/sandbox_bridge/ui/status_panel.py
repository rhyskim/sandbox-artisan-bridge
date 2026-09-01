"""Live status display: ET/BT temperatures plus connection/server indicators.

Review-board decision (feedback item 1): Rate-of-Rise is never rendered
here. RoasterState.et_ror/bt_ror stay schema-compatibility placeholders
(see core/models.py) that this panel never reads -- only et/bt and the
connection/server booleans are shown.

M9-6 (claude.md 8.5): this panel also hosts the one deliberate exception
to "GUI has no manual roaster control widgets" -- an always-visible
EMERGENCY STOP button. Like every other button in this codebase, it only
invokes a callback supplied by the caller (main_window.py) rather than
touching the bridge/worker itself -- StatusPanel stays a pure Tk consumer
with no knowledge of asyncio, bleak, or RoasterBridge.

M10-2 (plan.md 3-2): a second, narrower safety exception lives here too
-- a "Stop Cooling" button that lets the user halt an in-progress cooling
cycle straight from the bridge (via RoasterBridge.stop_cooling(), HSTOP
only) without depending on Artisan sending the right token at all. Same
"callback only, no bridge/worker knowledge" wiring as the emergency stop
button, just a less alarming color since it's not a full emergency
control.

M10-1 (plan.md 3-2): this panel also owns a "notice" label, separate from
error_label -- for non-error, good-news events (preheat target reached,
cooling finished) that would look wrong in error_label's red. See
show_notice()/clear_notice() below.
"""

from __future__ import annotations

from typing import Callable, Optional

import customtkinter as ctk

from sandbox_bridge.i18n.translator import Translator

_CONNECTED_COLOR = "#2FA84F"
_IDLE_COLOR = "gray"
_ERROR_COLOR = "#D9534F"
_EMERGENCY_HOVER_COLOR = "#B84440"
# M10-1: a distinct, non-error accent for good-news notices (preheat
# target reached, cooling finished) -- a blue/teal tone reads as neutral
# good news, clearly apart from _ERROR_COLOR's red.
_NOTICE_COLOR = "#2F86D9"
# M10-2: noticeable but deliberately less alarming than _ERROR_COLOR --
# this is a safety control (like emergency stop) but not a full-emergency
# one, so it gets its own amber/orange tone rather than reusing red.
_STOP_COOLING_COLOR = "#D98C2B"
_STOP_COOLING_HOVER_COLOR = "#B9741F"


class StatusPanel(ctk.CTkFrame):
    def __init__(
        self,
        master,
        translator: Translator,
        on_emergency_stop: Optional[Callable[[], None]] = None,
        on_stop_cooling: Optional[Callable[[], None]] = None,
    ) -> None:
        super().__init__(master)
        self.translator = translator
        self._on_emergency_stop = on_emergency_stop
        self._on_stop_cooling = on_stop_cooling

        self._et: Optional[int] = None
        self._bt: Optional[int] = None
        self._connected = False
        self._server_running = False
        self._server_address = ""

        self.et_label = ctk.CTkLabel(self, anchor="w")
        self.et_label.grid(row=0, column=0, sticky="ew", padx=6, pady=2)

        self.bt_label = ctk.CTkLabel(self, anchor="w")
        self.bt_label.grid(row=1, column=0, sticky="ew", padx=6, pady=2)

        self.connection_indicator = ctk.CTkLabel(self, anchor="w")
        self.connection_indicator.grid(row=2, column=0, sticky="ew", padx=6, pady=(8, 2))

        self.server_indicator = ctk.CTkLabel(self, anchor="w")
        self.server_indicator.grid(row=3, column=0, sticky="ew", padx=6, pady=2)

        # text="" is required here -- CTkLabel defaults to the literal
        # string "CTkLabel" when no text is given, and unlike the other
        # labels above, _render() (below) never touches this one (it's
        # only ever set on demand by show_error()/clear_error()), so
        # without this the placeholder text would be visibly wrong from
        # the moment the window first appears. Found via a screenshot of
        # the packaged M8 build -- no automated test had asserted on the
        # pristine initial state of this specific widget.
        self.error_label = ctk.CTkLabel(self, text="", anchor="w", text_color=_ERROR_COLOR, wraplength=360)
        self.error_label.grid(row=4, column=0, sticky="ew", padx=6, pady=(8, 2))

        # M10-1 (plan.md 3-2): same "text='' at construction" requirement
        # as error_label above -- this is a separate, non-error notice
        # label (preheat target reached / cooling finished) that _render()
        # never touches either; only show_notice()/clear_notice() do.
        self.notice_label = ctk.CTkLabel(
            self, text="", anchor="w", text_color=_NOTICE_COLOR, wraplength=360
        )
        self.notice_label.grid(row=5, column=0, sticky="ew", padx=6, pady=(2, 2))

        # M9-6 (claude.md 8.5): always accessible, no confirmation dialog --
        # this is a safety device, not a convenience control, so it fires
        # immediately on click. Red fg_color/hover so it visually stands
        # apart from every other (informational) widget in this panel.
        self.emergency_button = ctk.CTkButton(
            self,
            text=translator.tr("status.emergency_stop_button"),
            fg_color=_ERROR_COLOR,
            hover_color=_EMERGENCY_HOVER_COLOR,
            command=self._handle_emergency_stop,
        )
        self.emergency_button.grid(row=6, column=0, sticky="ew", padx=6, pady=(10, 6))

        # M10-2 (plan.md 3-2): always accessible, same safety-exception
        # rationale as the emergency stop button above -- but a narrower,
        # less alarming action (HSTOP only, via RoasterBridge.stop_cooling()),
        # so it gets its own amber color rather than reusing red.
        self.stop_cooling_button = ctk.CTkButton(
            self,
            text=translator.tr("status.stop_cooling_button"),
            fg_color=_STOP_COOLING_COLOR,
            hover_color=_STOP_COOLING_HOVER_COLOR,
            command=self._handle_stop_cooling,
        )
        self.stop_cooling_button.grid(row=7, column=0, sticky="ew", padx=6, pady=(0, 6))

        self.grid_columnconfigure(0, weight=1)

        self._render()
        translator.on_change(lambda _language: self._render())

    # --- state updates (called from main_window's event-queue drain) -----

    def update_reading(self, et: Optional[int], bt: Optional[int]) -> None:
        self._et = et
        self._bt = bt
        self._render_temperatures()

    def set_connected(self, connected: bool) -> None:
        self._connected = connected
        self._render_connection()

    def set_server_running(self, running: bool, address: str = "") -> None:
        self._server_running = running
        self._server_address = address
        self._render_server()

    def show_error(self, message: str) -> None:
        self.error_label.configure(text=message)

    def clear_error(self) -> None:
        self.error_label.configure(text="")

    # --- notices (M10-1, plan.md 3-2) ---------------------------------------

    def show_notice(self, text: str) -> None:
        """Show a non-error notice (preheat target reached, cooling
        finished). Deliberately a separate label/color from
        show_error()/error_label -- good news should never look like an
        alarm.
        """
        self.notice_label.configure(text=text)

    def clear_notice(self) -> None:
        self.notice_label.configure(text="")

    # --- emergency stop (M9-6) ---------------------------------------------

    def _handle_emergency_stop(self) -> None:
        if self._on_emergency_stop is not None:
            self._on_emergency_stop()

    # --- stop cooling (M10-2) -----------------------------------------------

    def _handle_stop_cooling(self) -> None:
        if self._on_stop_cooling is not None:
            self._on_stop_cooling()

    # --- rendering ---------------------------------------------------------

    def _render(self) -> None:
        self._render_temperatures()
        self._render_connection()
        self._render_server()
        self.emergency_button.configure(text=self.translator.tr("status.emergency_stop_button"))
        self.stop_cooling_button.configure(text=self.translator.tr("status.stop_cooling_button"))

    def _render_temperatures(self) -> None:
        et_text = "--" if self._et is None else f"{self._et}°C"
        bt_text = "--" if self._bt is None else f"{self._bt}°C"
        self.et_label.configure(text=f"{self.translator.tr('status.et_label')}: {et_text}")
        self.bt_label.configure(text=f"{self.translator.tr('status.bt_label')}: {bt_text}")

    def _render_connection(self) -> None:
        key = "status.connected" if self._connected else "status.disconnected"
        color = _CONNECTED_COLOR if self._connected else _IDLE_COLOR
        self.connection_indicator.configure(text=self.translator.tr(key), text_color=color)

    def _render_server(self) -> None:
        if self._server_running:
            port = self._server_address.rsplit(":", 1)[-1] if self._server_address else "?"
            status_text = self.translator.tr("status.server_running", port=port)
        else:
            status_text = self.translator.tr("status.server_stopped")
        color = _CONNECTED_COLOR if self._server_running else _IDLE_COLOR
        text = f"{self.translator.tr('status.server_label')}: {status_text}"
        self.server_indicator.configure(text=text, text_color=color)
