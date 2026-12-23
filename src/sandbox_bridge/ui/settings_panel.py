"""Language / theme / autoconnect settings panel.

Autoconnect toggle + help icon (review-board requirement): the
"[x] Autoconnect" switch sits next to a small circular "?" help
affordance (a proper round CTkButton, not a bracketed "(?)" text label).
Hovering it shows a translated tooltip (see ui/tooltip.py) explaining
what autoconnect does -- purely event-driven via <Enter>/<Leave>, so it
never blocks the customtkinter main loop.

This panel only flips the `autoconnect_enabled` setting and reports the
change upward (app.py persists it and performs the actual startup
reconnect sequence -- see app.py's docstring). This widget's scope is
strictly the on/off switch and its persistence.

M10-1 (plan.md 3-2): this panel also owns the app's first two numeric
input widgets -- preheat target temperature and cooling auto-stop
temperature (both CTkEntry). Committed on <Return> or focus-out (not on
every keystroke, so an in-progress edit like "17" typing towards "170"
never fires a callback with a half-typed value); an invalid commit (not a
parseable int, or out of the safe range) is handled by silently
reverting the entry's displayed text back to the last known-good value
-- never raises, never shows a dialog, matching this codebase's "an
audio/config glitch must never crash the bridge" spirit (see
utils/sound.py for the same principle elsewhere). Real hardware-safety
enforcement (the actual clamp) still lives in core/bridge.py's
set_preheat_target/set_cooling_auto_stop -- these ranges are a UI-side
first line of defense so the user gets silent-revert feedback instead of
an out-of-range value ever reaching the bridge at all.

Preheat pre-alert row: an on/off switch plus an N entry (1-50C, same commit
rules as above) and a helper label showing the resulting alert temperature
(preheat target - N), or an "off" text when the switch is off (the entry is
disabled then). Both halves are reported together through
on_preheat_pre_alert_change(enabled, N).
"""

from __future__ import annotations

from typing import Callable

import customtkinter as ctk

from sandbox_bridge.config.settings import (
    PREHEAT_PRE_ALERT_MAX_C,
    PREHEAT_PRE_ALERT_MIN_C,
    Settings,
)
from sandbox_bridge.i18n.translator import Translator
from sandbox_bridge.ui.tooltip import Tooltip

_LANGUAGE_DISPLAY = {"ko": "한국어", "en": "English"}
_LANGUAGE_BY_DISPLAY = {v: k for k, v in _LANGUAGE_DISPLAY.items()}

# M10-1 (plan.md 3-2): safe input ranges for the two new numeric entries,
# mirrored from core/bridge.py's own clamp constants (kept as separate,
# UI-local constants rather than importing bridge's private
# underscore-prefixed ones -- this panel has no other reason to import
# core/bridge.py at all, and a UI-side range check is a first line of
# defense, not the actual safety enforcement).
PREHEAT_TARGET_MIN_C = 60
PREHEAT_TARGET_MAX_C = 230
COOLING_AUTO_STOP_MIN_C = 30
COOLING_AUTO_STOP_MAX_C = 80


class SettingsPanel(ctk.CTkFrame):
    def __init__(
        self,
        master,
        translator: Translator,
        settings: Settings,
        on_language_change: Callable[[str], None],
        on_theme_change: Callable[[str], None],
        on_autoconnect_toggle: Callable[[bool], None],
        on_preheat_target_change: Callable[[int], None],
        on_cooling_auto_stop_change: Callable[[int], None],
        on_preheat_pre_alert_change: Callable[[bool, int], None],
    ) -> None:
        super().__init__(master)
        self.translator = translator
        self.on_language_change = on_language_change
        self.on_theme_change = on_theme_change
        self.on_autoconnect_toggle = on_autoconnect_toggle
        self.on_preheat_target_change = on_preheat_target_change
        self.on_cooling_auto_stop_change = on_cooling_auto_stop_change
        # Called with (enabled, N) whenever either half of the preheat
        # pre-alert setting changes.
        self.on_preheat_pre_alert_change = on_preheat_pre_alert_change
        # Last known-good values, for silently reverting an invalid commit
        # (see module docstring) -- tracked independently of the entry
        # widgets' live (possibly currently-invalid, mid-edit) text.
        self._preheat_target_c = settings.preheat_target_c
        self._cooling_auto_stop_c = settings.cooling_auto_stop_c
        self._preheat_pre_alert_enabled = settings.preheat_pre_alert_enabled
        self._preheat_pre_alert_c = settings.preheat_pre_alert_c
        # Tracked independently of the dropdown's displayed (translated)
        # label -- reading the label back to infer the theme would break
        # the instant a language switch happens (see _retranslate).
        self._current_theme = settings.theme

        self.grid_columnconfigure(1, weight=1)

        self.title_label = ctk.CTkLabel(
            self, text=translator.tr("settings.title"), font=ctk.CTkFont(weight="bold")
        )
        self.title_label.grid(row=0, column=0, columnspan=3, sticky="w", padx=6, pady=(6, 10))

        self.language_label = ctk.CTkLabel(self, text=translator.tr("settings.language_label"))
        self.language_label.grid(row=1, column=0, sticky="w", padx=6, pady=4)
        self.language_menu = ctk.CTkOptionMenu(
            self, values=self._language_display_values(), command=self._handle_language_selected
        )
        self.language_menu.set(self._display_for_language(settings.language))
        self.language_menu.grid(row=1, column=1, sticky="w", padx=6, pady=4)

        self.theme_label = ctk.CTkLabel(self, text=translator.tr("settings.theme_label"))
        self.theme_label.grid(row=2, column=0, sticky="w", padx=6, pady=4)
        self.theme_menu = ctk.CTkOptionMenu(
            self, values=self._theme_display_values(), command=self._handle_theme_selected
        )
        self.theme_menu.set(self._display_for_theme(settings.theme))
        self.theme_menu.grid(row=2, column=1, sticky="w", padx=6, pady=4)

        # --- autoconnect toggle + circular "?" help affordance ----------------
        self.autoconnect_switch = ctk.CTkSwitch(
            self,
            text=translator.tr("settings.autoconnect_label"),
            command=self._handle_autoconnect_toggled,
        )
        if settings.autoconnect_enabled:
            self.autoconnect_switch.select()
        else:
            self.autoconnect_switch.deselect()
        self.autoconnect_switch.grid(row=3, column=0, sticky="w", padx=6, pady=(12, 6))

        # A true circle needs equal width/height with corner_radius set to
        # exactly half that -- a CTkButton (not CTkLabel) so it gets a
        # proper hover state like any other button in the app, but with no
        # `command` bound: clicking it does nothing, only hovering matters.
        _HELP_ICON_SIZE = 20
        self.help_icon = ctk.CTkButton(
            self,
            text="?",
            width=_HELP_ICON_SIZE,
            height=_HELP_ICON_SIZE,
            corner_radius=_HELP_ICON_SIZE // 2,
            border_width=0,
            fg_color=("#D8D8D8", "#3A3A3A"),
            hover_color=("#C6C6C6", "#4A4A4A"),
            text_color=("#3A3A3A", "#D8D8D8"),
            font=ctk.CTkFont(size=12, weight="bold"),
            command=None,
            cursor="question_arrow",
        )
        self.help_icon.grid(row=3, column=1, sticky="w", padx=(0, 6), pady=(12, 6))
        self.autoconnect_tooltip = Tooltip(
            self.help_icon, text=translator.tr("settings.autoconnect_help")
        )

        # --- M10-1: preheat target / cooling auto-stop numeric entries --------
        self.preheat_target_label = ctk.CTkLabel(
            self, text=translator.tr("settings.preheat_target_label")
        )
        self.preheat_target_label.grid(row=4, column=0, sticky="w", padx=6, pady=4)
        self.preheat_target_entry = ctk.CTkEntry(self, width=80)
        self.preheat_target_entry.insert(0, str(self._preheat_target_c))
        self.preheat_target_entry.grid(row=4, column=1, sticky="w", padx=6, pady=4)
        self.preheat_target_entry.bind("<Return>", self._handle_preheat_target_commit)
        self.preheat_target_entry.bind("<FocusOut>", self._handle_preheat_target_commit)

        self.cooling_auto_stop_label = ctk.CTkLabel(
            self, text=translator.tr("settings.cooling_auto_stop_label")
        )
        self.cooling_auto_stop_label.grid(row=5, column=0, sticky="w", padx=6, pady=4)
        self.cooling_auto_stop_entry = ctk.CTkEntry(self, width=80)
        self.cooling_auto_stop_entry.insert(0, str(self._cooling_auto_stop_c))
        self.cooling_auto_stop_entry.grid(row=5, column=1, sticky="w", padx=6, pady=4)
        self.cooling_auto_stop_entry.bind("<Return>", self._handle_cooling_auto_stop_commit)
        self.cooling_auto_stop_entry.bind("<FocusOut>", self._handle_cooling_auto_stop_commit)

        # --- preheat pre-alert: on/off switch + N entry + helper text ---------
        # Helper shows the resulting alert temperature (target - N) and
        # follows both entries as the user types; the value itself is only
        # committed on <Return>/<FocusOut>, like the entries above.
        self.preheat_pre_alert_label = ctk.CTkLabel(
            self, text=translator.tr("settings.preheat_pre_alert_label")
        )
        self.preheat_pre_alert_label.grid(row=6, column=0, sticky="w", padx=6, pady=4)
        self.preheat_pre_alert_row = ctk.CTkFrame(self, fg_color="transparent")
        self.preheat_pre_alert_row.grid(row=6, column=1, columnspan=2, sticky="w", padx=6, pady=4)
        self.preheat_pre_alert_switch = ctk.CTkSwitch(
            self.preheat_pre_alert_row,
            text="",
            width=40,
            command=self._handle_preheat_pre_alert_toggled,
        )
        if self._preheat_pre_alert_enabled:
            self.preheat_pre_alert_switch.select()
        else:
            self.preheat_pre_alert_switch.deselect()
        self.preheat_pre_alert_switch.grid(row=0, column=0, sticky="w")
        self.preheat_pre_alert_entry = ctk.CTkEntry(self.preheat_pre_alert_row, width=50)
        self.preheat_pre_alert_entry.insert(0, str(self._preheat_pre_alert_c))
        self.preheat_pre_alert_entry.grid(row=0, column=1, sticky="w", padx=(0, 6))
        self.preheat_pre_alert_entry.bind("<Return>", self._handle_preheat_pre_alert_commit)
        self.preheat_pre_alert_entry.bind("<FocusOut>", self._handle_preheat_pre_alert_commit)
        # wraplength keeps the row inside the 480px-wide window (the
        # English labels in column 0 are the widest); a longer translation
        # wraps instead of clipping.
        self.preheat_pre_alert_helper = ctk.CTkLabel(
            self.preheat_pre_alert_row, text="", anchor="w", justify="left", wraplength=140
        )
        self.preheat_pre_alert_helper.grid(row=0, column=2, sticky="w")

        for entry in (self.preheat_target_entry, self.preheat_pre_alert_entry):
            entry.bind("<KeyRelease>", self._render_preheat_pre_alert_helper, add="+")
        self._apply_preheat_pre_alert_state()

        translator.on_change(self._retranslate)

    # --- language/theme display helpers -----------------------------------

    def _language_display_values(self) -> list:
        return [_LANGUAGE_DISPLAY.get(code, code) for code in self.translator.available_languages()]

    @staticmethod
    def _display_for_language(code: str) -> str:
        return _LANGUAGE_DISPLAY.get(code, code)

    def _theme_display_values(self) -> list:
        return [self.translator.tr("settings.theme_light"), self.translator.tr("settings.theme_dark")]

    def _display_for_theme(self, theme: str) -> str:
        return self.translator.tr("settings.theme_dark" if theme == "dark" else "settings.theme_light")

    # --- user actions ----------------------------------------------------

    def _handle_language_selected(self, display_value: str) -> None:
        code = _LANGUAGE_BY_DISPLAY.get(display_value, display_value)
        self.on_language_change(code)

    def _handle_theme_selected(self, display_value: str) -> None:
        theme = "dark" if display_value == self.translator.tr("settings.theme_dark") else "light"
        self._current_theme = theme
        self.on_theme_change(theme)

    def _handle_autoconnect_toggled(self) -> None:
        self.on_autoconnect_toggle(bool(self.autoconnect_switch.get()))

    # --- M10-1: preheat target / cooling auto-stop numeric entries ---------

    def _handle_preheat_target_commit(self, _event=None) -> None:
        self._preheat_target_c = self._commit_numeric_entry(
            self.preheat_target_entry,
            current_value=self._preheat_target_c,
            min_value=PREHEAT_TARGET_MIN_C,
            max_value=PREHEAT_TARGET_MAX_C,
            on_change=self.on_preheat_target_change,
        )
        self._render_preheat_pre_alert_helper()

    def _handle_cooling_auto_stop_commit(self, _event=None) -> None:
        self._cooling_auto_stop_c = self._commit_numeric_entry(
            self.cooling_auto_stop_entry,
            current_value=self._cooling_auto_stop_c,
            min_value=COOLING_AUTO_STOP_MIN_C,
            max_value=COOLING_AUTO_STOP_MAX_C,
            on_change=self.on_cooling_auto_stop_change,
        )

    # --- preheat pre-alert -------------------------------------------------

    def _handle_preheat_pre_alert_commit(self, _event=None) -> None:
        self._preheat_pre_alert_c = self._commit_numeric_entry(
            self.preheat_pre_alert_entry,
            current_value=self._preheat_pre_alert_c,
            min_value=PREHEAT_PRE_ALERT_MIN_C,
            max_value=PREHEAT_PRE_ALERT_MAX_C,
            on_change=lambda value: self.on_preheat_pre_alert_change(
                self._preheat_pre_alert_enabled, value
            ),
        )
        self._render_preheat_pre_alert_helper()

    def _handle_preheat_pre_alert_toggled(self) -> None:
        # Settle a half-typed N first (an invalid one reverts) so the single
        # callback below reports the value actually in effect. The entry is
        # re-enabled for this because a disabled Tk entry ignores the
        # revert's delete/insert.
        self.preheat_pre_alert_entry.configure(state="normal")
        self._preheat_pre_alert_c = self._commit_numeric_entry(
            self.preheat_pre_alert_entry,
            current_value=self._preheat_pre_alert_c,
            min_value=PREHEAT_PRE_ALERT_MIN_C,
            max_value=PREHEAT_PRE_ALERT_MAX_C,
            on_change=lambda _value: None,
        )
        self._preheat_pre_alert_enabled = bool(self.preheat_pre_alert_switch.get())
        self._apply_preheat_pre_alert_state()
        self.on_preheat_pre_alert_change(self._preheat_pre_alert_enabled, self._preheat_pre_alert_c)

    def _apply_preheat_pre_alert_state(self) -> None:
        """Entry enabled only while the switch is on; helper follows."""
        state = "normal" if self._preheat_pre_alert_enabled else "disabled"
        self.preheat_pre_alert_entry.configure(state=state)
        self._render_preheat_pre_alert_helper()

    def _render_preheat_pre_alert_helper(self, _event=None) -> None:
        if not self._preheat_pre_alert_enabled:
            text = self.translator.tr("settings.preheat_pre_alert_off")
        else:
            # Live preview: use what's typed right now when it's a valid
            # value, otherwise the last committed one.
            target = self._entry_value_or(
                self.preheat_target_entry,
                self._preheat_target_c,
                PREHEAT_TARGET_MIN_C,
                PREHEAT_TARGET_MAX_C,
            )
            delta = self._entry_value_or(
                self.preheat_pre_alert_entry,
                self._preheat_pre_alert_c,
                PREHEAT_PRE_ALERT_MIN_C,
                PREHEAT_PRE_ALERT_MAX_C,
            )
            text = self.translator.tr("settings.preheat_pre_alert_helper", temp=target - delta)
        self.preheat_pre_alert_helper.configure(text=text)

    @staticmethod
    def _entry_value_or(entry: ctk.CTkEntry, fallback: int, min_value: int, max_value: int) -> int:
        try:
            value = int(entry.get().strip())
        except ValueError:
            return fallback
        return value if min_value <= value <= max_value else fallback

    @staticmethod
    def _commit_numeric_entry(
        entry: ctk.CTkEntry,
        *,
        current_value: int,
        min_value: int,
        max_value: int,
        on_change: Callable[[int], None],
    ) -> int:
        """Shared commit logic for both numeric entries above.

        On a bound <Return>/<FocusOut>, try to parse the entry's current
        text as an int in [min_value, max_value]. On success and only if
        the value actually changed, invoke `on_change` and return the new
        value. On *any* failure (not a number, out of range) -- silently
        (no error dialog, no exception) revert the entry's displayed text
        back to `current_value` and return it unchanged. This is a
        deliberately narrow try/except (ValueError only) around exactly
        the parse step -- a bug elsewhere in this method must not be
        swallowed the same way a user's typo is.
        """
        raw = entry.get().strip()
        try:
            value = int(raw)
        except ValueError:
            value = None
        if value is None or not (min_value <= value <= max_value):
            entry.delete(0, "end")
            entry.insert(0, str(current_value))
            return current_value
        if value != current_value:
            on_change(value)
        return value

    # --- language switch re-render -----------------------------------------

    def _retranslate(self, _language: str) -> None:
        self.title_label.configure(text=self.translator.tr("settings.title"))

        self.language_label.configure(text=self.translator.tr("settings.language_label"))
        self.language_menu.configure(values=self._language_display_values())
        self.language_menu.set(self._display_for_language(self.translator.language))

        self.theme_label.configure(text=self.translator.tr("settings.theme_label"))
        self.theme_menu.configure(values=self._theme_display_values())
        self.theme_menu.set(self._display_for_theme(self._current_theme))

        self.autoconnect_switch.configure(text=self.translator.tr("settings.autoconnect_label"))
        self.autoconnect_tooltip.update_text(self.translator.tr("settings.autoconnect_help"))

        self.preheat_target_label.configure(text=self.translator.tr("settings.preheat_target_label"))
        self.cooling_auto_stop_label.configure(
            text=self.translator.tr("settings.cooling_auto_stop_label")
        )
        self.preheat_pre_alert_label.configure(
            text=self.translator.tr("settings.preheat_pre_alert_label")
        )
        self._render_preheat_pre_alert_helper()
