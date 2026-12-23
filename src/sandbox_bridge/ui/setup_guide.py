"""Artisan setup guide window (M9-7, claude.md 6.3-6.4 / 7.2-4; command
table corrected in M10-2, plan.md 3-2).

M10-2 root-cause fix (plan.md 3-2's "쿨링 오작동" investigation): this
window used to tell users to wire Artisan's DROP/OFF/COOL END buttons
directly to raw wire commands (`HSTOP`/`COOLING`). That bypassed
core/bridge.py's `handle_artisan_command` safety net entirely (Artisan
was never sending the "DROP"/"OFF"/"COOLING_STOP" *tokens* that net
actually branches on) -- and, as M11's vendor-app BLE capture later
confirmed (plan.md 3-3, claude.md 10), `COOLING` was not even a real
wire command in the first place: it never appears in the genuine app's
BLE traffic, and sending it produced no cooling temperature frames on
real hardware at all. Every button below now sends a virtual safety
token, not a wire command; the bridge is what decides the real
HSTOP/COTIME sequence for each session state.

The real accessibility bottleneck for a non-developer user isn't BLE
scanning (device_panel.py already makes that one click) -- it's Artisan's
own WebSocket/Events/Sliders configuration screens, which require typing
several exact, easy-to-typo command strings into the right fields. An
Artisan settings preset file (`Sandbox_R1.aset`) would remove this step
entirely, but its on-disk format is undocumented and reverse-engineering
it well enough to ship blind (with no real Artisan install available to
verify against) was judged too risky for this milestone -- see plan.md's
M9-7 note and README.md's follow-up-tasks section. This window is the
documented fallback: it can't click the buttons in Artisan for the user,
but it removes the "typing exactly right" risk by making every command
string copy-pasteable via a dedicated [Copy] button.

Kept entirely separate from ui/main_window.py's Core-facing wiring: this
window never touches AsyncWorker/RoasterBridge/bleak/websockets at all --
it only reads a `port` integer (for step 2's display text) and a
Translator, and writes to the OS clipboard via Tk's own
clipboard_clear()/clipboard_append() (no external dependency, per
claude.md's "표준 라이브러리만" spirit for this kind of thing).

Rebuilt fresh every time it's opened (see main_window.py's
_open_setup_guide) rather than kept alive and live-retranslated in place
across a language switch -- simpler, and the guide is a short-lived
"look something up" window a user is very unlikely to keep open while
also flipping the settings-panel language toggle.
"""

from __future__ import annotations

import customtkinter as ctk

from sandbox_bridge.i18n.translator import Translator
from sandbox_bridge.ui.theme import apply_window_icon

_COPY_FEEDBACK_MS = 1200
_WRAP_LENGTH = 480

# --- exact command strings (claude.md 6.3) ----------------------------------
# These are wire-level/Artisan-syntax strings, not UI copy -- deliberately
# NOT run through Translator.tr() (which would risk str.format() choking on
# the literal, un-doubled "{}" placeholder in the slider commands below).
# Identical for every UI language.
_DATA_REQUEST_VALUE = "getData"
_SAMPLING_COMMAND = 'send({ "pushMessage": "HPTEMP" })'
# M10-2 (plan.md 3-2): START now sends the virtual "PREHEAT" token (no
# args) instead of hardcoding a target temperature into the Artisan event
# -- core/bridge.py's handle_artisan_command rewrites a bare "PREHEAT"
# into "PREHEAT {settings.preheat_target_c}" using whatever target the
# user configured in the settings panel (M10-1), so the temperature is no
# longer frozen at 170 inside an Artisan config field the user can't see.
_START_COMMAND = 'send({ "pushMessage": "PREHEAT" })'
# CHARGE is unchanged -- HSTART is already the real wire command that
# opens the roasting session (claude.md 6.2), not a safety-net token.
_CHARGE_COMMAND = 'send({ "pushMessage": "HSTART" })'
# M10-2 root-cause fix: DROP/OFF/COOL END now send the bridge's own
# virtual safety tokens ("DROP"/"OFF"/"COOLING_STOP"), not raw wire
# commands -- see this module's docstring for why sending HSTOP/COOLING
# directly here was the actual cause of the observed "cooling won't stop"
# real-hardware bug.
_DROP_COMMAND = 'send({ "pushMessage": "DROP" })'
_OFF_COMMAND = 'send({ "pushMessage": "OFF" })'
_COOL_END_COMMAND = 'send({ "pushMessage": "COOLING_STOP" })'
# Custom-slider syntax requires doubled JSON braces ({{/}}) as Artisan-side
# escaping; the single, un-doubled {} is Artisan's own placeholder for the
# live slider value (claude.md 6.3) -- copied verbatim, brace-count intact.
_AIR_SLIDER_COMMAND = 'send({{ "pushMessage": "DRAW {}" }})'
_DRUM_SLIDER_COMMAND = 'send({{ "pushMessage": "DRUM {}" }})'
_BURNER_SLIDER_COMMAND = 'send({{ "pushMessage": "HEAT {}" }})'


class _CommandRow(ctk.CTkFrame):
    """One paste-able command: a translated label, a read-only "code box"
    label showing the exact command text, and a [Copy] button.

    A CTkLabel (not CTkEntry) displays the command -- CTkEntry's
    read-only-state support is uncertain across customtkinter versions,
    and a label sidesteps that entirely while still letting a test (or a
    sighted user) read the exact string via `.cget("text")`/eyeballing.
    """

    def __init__(self, master, translator: Translator, label: str, command: str) -> None:
        super().__init__(master, fg_color="transparent")
        self.translator = translator
        self.command = command
        self._reset_after_id: str | None = None

        self.grid_columnconfigure(0, weight=1)

        self.label = ctk.CTkLabel(self, text=label, anchor="w")
        self.label.grid(row=0, column=0, columnspan=2, sticky="ew", padx=2, pady=(2, 0))

        self.command_box = ctk.CTkLabel(
            self,
            text=command,
            anchor="w",
            justify="left",
            font=ctk.CTkFont(family="Consolas", size=12),
            fg_color=("#EAEAEA", "#2A2A2A"),
            corner_radius=6,
            wraplength=_WRAP_LENGTH,
        )
        self.command_box.grid(row=1, column=0, sticky="ew", padx=(2, 6), pady=(2, 8), ipady=4, ipadx=6)

        self.copy_button = ctk.CTkButton(
            self, text=translator.tr("guide.copy_button"), width=70, command=self._handle_copy
        )
        self.copy_button.grid(row=1, column=1, sticky="ne", padx=(0, 2), pady=(2, 8))

    def _handle_copy(self) -> None:
        self.clipboard_clear()
        self.clipboard_append(self.command)
        self.copy_button.configure(text=self.translator.tr("guide.copied_button"))
        if self._reset_after_id is not None:
            try:
                self.after_cancel(self._reset_after_id)
            except Exception:
                pass
        self._reset_after_id = self.after(_COPY_FEEDBACK_MS, self._reset_copy_label)

    def _reset_copy_label(self) -> None:
        self._reset_after_id = None
        self.copy_button.configure(text=self.translator.tr("guide.copy_button"))


class SetupGuideWindow(ctk.CTkToplevel):
    """Step-by-step Artisan configuration guide (claude.md 6.3/6.4)."""

    def __init__(self, master, translator: Translator, port: int) -> None:
        super().__init__(master)
        self.translator = translator
        self.title(translator.tr("guide.window_title"))
        apply_window_icon(self)
        self.after(300, self._reapply_icon)
        self.geometry("560x680")
        self.minsize(480, 400)

        scroll = ctk.CTkScrollableFrame(self)
        scroll.pack(fill="both", expand=True, padx=12, pady=12)

        self._body(
            scroll,
            translator.tr("guide.intro"),
            pady=(0, 14),
        )

        # --- step 1: device -------------------------------------------------
        self._title(scroll, translator.tr("guide.step1_title"))
        self._body(scroll, translator.tr("guide.step1_body"))

        # --- step 2: port ----------------------------------------------------
        self._title(scroll, translator.tr("guide.step2_title"))
        self._body(scroll, translator.tr("guide.step2_body", port=port))
        self.data_request_row = _CommandRow(
            scroll, translator, translator.tr("guide.step2_data_request_label"), _DATA_REQUEST_VALUE
        )
        self.data_request_row.pack(fill="x", pady=2)
        # M10-5 (plan.md 3-2): emphasized notice #1 -- real-hardware root
        # cause of "ET/BT never showed up in Artisan" (problem 2 in
        # plan.md's M10 diagnosis): the bridge itself was already
        # answering `getData` correctly, but Artisan's own Input1/Input2
        # Node + Mode fields were left blank in the user's config.
        self.websocket_nodes_notice = self._notice(
            scroll, translator.tr("guide.notice_websocket_nodes")
        )
        self.websocket_nodes_notice.pack(fill="x", pady=(2, 4))

        # --- step 3: sampling --------------------------------------------------
        self._title(scroll, translator.tr("guide.step3_title"))
        self._body(scroll, translator.tr("guide.step3_body"))
        self.sampling_row = _CommandRow(
            scroll, translator, translator.tr("guide.step3_command_label"), _SAMPLING_COMMAND
        )
        self.sampling_row.pack(fill="x", pady=2)

        # --- step 4: event buttons ----------------------------------------------
        self._title(scroll, translator.tr("guide.step4_title"))
        self._body(scroll, translator.tr("guide.step4_body"))
        self.start_row = _CommandRow(scroll, translator, translator.tr("guide.event_start_label"), _START_COMMAND)
        self.start_row.pack(fill="x", pady=2)
        self.charge_row = _CommandRow(scroll, translator, translator.tr("guide.event_charge_label"), _CHARGE_COMMAND)
        self.charge_row.pack(fill="x", pady=2)
        self.drop_row = _CommandRow(scroll, translator, translator.tr("guide.event_drop_label"), _DROP_COMMAND)
        self.drop_row.pack(fill="x", pady=2)
        self.off_row = _CommandRow(scroll, translator, translator.tr("guide.event_off_label"), _OFF_COMMAND)
        self.off_row.pack(fill="x", pady=2)
        self.cool_end_row = _CommandRow(
            scroll, translator, translator.tr("guide.event_cool_end_label"), _COOL_END_COMMAND
        )
        self.cool_end_row.pack(fill="x", pady=2)

        # M10-5 (plan.md 3-2): emphasized notice #2 -- a real user
        # environment was found with leftover startRoasting/endRoasting
        # values in Artisan's "Message History" fields (harmless, but a
        # source of confusion during the M10 real-hardware investigation).
        self.message_history_notice = self._notice(
            scroll, translator.tr("guide.notice_message_history")
        )
        self.message_history_notice.pack(fill="x", pady=(4, 2))

        # --- step 5: sliders -----------------------------------------------------
        self._title(scroll, translator.tr("guide.step5_title"))
        self._body(scroll, translator.tr("guide.step5_body"))
        self.air_row = _CommandRow(scroll, translator, translator.tr("guide.slider_air_label"), _AIR_SLIDER_COMMAND)
        self.air_row.pack(fill="x", pady=2)
        self.drum_row = _CommandRow(
            scroll, translator, translator.tr("guide.slider_drum_label"), _DRUM_SLIDER_COMMAND
        )
        self.drum_row.pack(fill="x", pady=2)
        self.burner_row = _CommandRow(
            scroll, translator, translator.tr("guide.slider_burner_label"), _BURNER_SLIDER_COMMAND
        )
        self.burner_row.pack(fill="x", pady=2)

        # --- step 6: temperature unit -------------------------------------------
        self._title(scroll, translator.tr("guide.step6_title"))
        self._body(scroll, translator.tr("guide.step6_body"))

        # --- follow-up note (.aset preset not yet implemented) ------------------
        self._body(
            scroll,
            translator.tr("guide.followup_note"),
            text_color=("#7A7A7A", "#AAAAAA"),
            pady=(14, 0),
        )

    def _reapply_icon(self) -> None:
        if self.winfo_exists():
            apply_window_icon(self)

    # --- small layout helpers ------------------------------------------------

    def _title(self, parent, text: str) -> None:
        ctk.CTkLabel(parent, text=text, anchor="w", font=ctk.CTkFont(weight="bold")).pack(
            fill="x", pady=(12, 2)
        )

    def _body(self, parent, text: str, *, pady=(0, 4), text_color=None) -> None:
        kwargs = {} if text_color is None else {"text_color": text_color}
        ctk.CTkLabel(parent, text=text, anchor="w", justify="left", wraplength=_WRAP_LENGTH, **kwargs).pack(
            fill="x", pady=pady
        )

    def _notice(self, parent, text: str) -> ctk.CTkLabel:
        """An emphasized notice label (M10-5, plan.md 3-2) -- visually
        distinct (bold, amber-toned background) from the plain step-body
        text above, for the two real-hardware-investigation call-outs
        this milestone adds (websocket input node config, message-history
        fields). Returned (not packed here) so callers can pack it and
        keep a named attribute the same way _CommandRow instances are
        kept, for tests to find it.
        """
        return ctk.CTkLabel(
            parent,
            text=text,
            anchor="w",
            justify="left",
            wraplength=_WRAP_LENGTH,
            font=ctk.CTkFont(weight="bold"),
            text_color=("#8A5A00", "#FFC24B"),
            fg_color=("#FFF2D6", "#3A2F14"),
            corner_radius=6,
            padx=8,
            pady=6,
        )
