"""Root customtkinter window.

Assembles device_panel / status_panel / settings_panel around an
already-built RoasterBridge running on an already-started background
AsyncWorker, and drains the bridge's ui_events queue.Queue on a
root.after() tick -- the thread-safe Core-to-UI pattern claude.md
mandates (section 4: async loop decoupling).

MainWindow does not construct its own Settings/AsyncWorker/RoasterBridge
-- app.py (the top-level assembly layer) builds those, performs the
startup autoconnect attempt, and only then hands them to MainWindow. This
keeps MainWindow a pure GUI consumer of Core and keeps app.py the single
place that decides process bootstrap order.

Rule enforced throughout this module and its child panels: widgets are
only ever touched from code running on the Tk main thread (constructor,
button callbacks, and _drain_events below). Anything that talks to
bleak/websockets is submitted to the background loop via
`self.worker.submit(coroutine)` and never awaited or blocked on here.
"""

from __future__ import annotations

import queue
import webbrowser
from typing import Callable, Optional

import customtkinter as ctk

from sandbox_bridge.async_worker import AsyncWorker
from sandbox_bridge.config.settings import Settings, save_settings
from sandbox_bridge.core.bridge import RoasterBridge
from sandbox_bridge.core.models import ControllerEvent, DeviceInfo
from sandbox_bridge.i18n.translator import Translator
from sandbox_bridge.ui.device_panel import DevicePanel
from sandbox_bridge.ui.notice_popup import NoticePopup
from sandbox_bridge.ui.settings_panel import SettingsPanel
from sandbox_bridge.ui.setup_guide import SetupGuideWindow
from sandbox_bridge.ui.status_panel import StatusPanel
from sandbox_bridge.ui.theme import apply_theme, apply_ui_font, apply_window_icon
from sandbox_bridge.ui.tooltip import Tooltip
from sandbox_bridge.utils import sound
from sandbox_bridge.utils.links import feedback_url
from sandbox_bridge.utils.logging_setup import get_logger

logger = get_logger(__name__)

_EVENT_POLL_INTERVAL_MS = 150

# Notice kinds that belong to one preheat cycle. CHARGE (roast_started) and a
# new preheat (preheat_started) clear these; cooling_complete is not one of
# them and stays until something replaces it.
_PREHEAT_NOTICE_KINDS = frozenset({"preheat_target_reached", "preheat_pre_alert"})


class MainWindow(ctk.CTk):
    def __init__(
        self,
        settings: Settings,
        worker: AsyncWorker,
        bridge: RoasterBridge,
        ui_events: "queue.Queue[ControllerEvent]",
    ) -> None:
        super().__init__()

        self.settings = settings
        self.worker = worker
        self.bridge = bridge
        self.ui_events = ui_events

        self.translator = Translator(language=self.settings.language)
        apply_theme(self.settings.theme)
        apply_ui_font()  # before any child widget is built
        # customtkinter installs its own logo ~200ms after creation unless an
        # icon is already set; set ours now and again after its timer fired.
        apply_window_icon(self)
        self.after(300, lambda: apply_window_icon(self))

        self.title(self.translator.tr("app.title"))
        # Default/minimum height bumped (was 480/420) -- the settings panel
        # has grown since those numbers were picked (preheat target, cooling
        # auto-stop, autoconnect toggle, language/theme all stacked below
        # device/status panels) and the bottom content (guide button) was
        # getting clipped on first launch, real-hardware feedback 2026-09-01.
        # Minimum height raised to 720 for the preheat pre-alert settings row
        # (at 700 the guide button's bottom edge was cut off). Raised to 745
        # for the feedback link button below the guide button (content needs
        # ~738 logical px).
        self.geometry("480x800")
        self.minsize(440, 745)

        # Brand header (2026-09-01): the OS title bar text (self.title()
        # above) is native Windows chrome -- Tk/customtkinter cannot
        # restyle its font or color, so it stays plain white-on-dark like
        # every other window's titlebar. This in-window label is what
        # actually carries the roastlink.rhyskim.workers.dev site's brand
        # treatment (Roaster Flame #FF6B35, bold) into the app itself.
        self.brand_label = ctk.CTkLabel(
            self,
            text=self.translator.tr("app.title"),
            font=ctk.CTkFont(size=22, weight="bold"),
            text_color="#FF6B35",
        )
        self.brand_label.pack(fill="x", padx=12, pady=(12, 0))
        self.translator.on_change(self._retranslate_brand_label)

        self.device_panel = DevicePanel(
            self,
            translator=self.translator,
            on_scan=self._on_scan_clicked,
            on_connect=self._on_connect_clicked,
            on_disconnect=self._on_disconnect_clicked,
        )
        self.device_panel.pack(fill="x", padx=12, pady=(12, 6))

        self.status_panel = StatusPanel(
            self,
            translator=self.translator,
            on_emergency_stop=self._on_emergency_stop_clicked,
            on_stop_cooling=self._on_stop_cooling_clicked,
        )
        self.status_panel.pack(fill="x", padx=12, pady=6)

        self.settings_panel = SettingsPanel(
            self,
            translator=self.translator,
            settings=self.settings,
            on_language_change=self._on_language_change,
            on_theme_change=self._on_theme_change,
            on_autoconnect_toggle=self._on_autoconnect_toggle,
            on_preheat_target_change=self._on_preheat_target_change,
            on_cooling_auto_stop_change=self._on_cooling_auto_stop_change,
            on_preheat_pre_alert_change=self._on_preheat_pre_alert_change,
        )
        self.settings_panel.pack(fill="x", padx=12, pady=6)

        # M9-7: the setup guide's "open" affordance lives on the main
        # window itself (per claude.md/plan.md), not buried in a panel --
        # it's a one-time-per-session task most users will only ever need
        # once, right after installing.
        self.guide_button = ctk.CTkButton(
            self,
            text=self.translator.tr("settings.guide_open_button"),
            command=self._open_setup_guide,
        )
        self.guide_button.pack(fill="x", padx=12, pady=(0, 4))
        self.translator.on_change(self._retranslate_guide_button)

        # Link-style button to the website's feedback/updates section.
        # Font family is left to the CTkFont default (Malgun Gothic on
        # Windows via apply_ui_font) so Hangul renders properly.
        self.feedback_button = ctk.CTkButton(
            self,
            text=self.translator.tr("settings.feedback_link"),
            command=self._open_feedback_page,
            font=ctk.CTkFont(underline=True),
            fg_color="transparent",
            hover_color=("#E8E8E8", "#2F2F2F"),
            text_color=("#C2410C", "#FF6B35"),
            cursor="hand2",
        )
        self.feedback_button.pack(fill="x", padx=12, pady=(0, 10))
        self.feedback_tooltip = Tooltip(
            self.feedback_button, text=feedback_url(self.translator.language)
        )
        self.translator.on_change(self._retranslate_feedback_button)

        self._setup_guide_window: Optional[SetupGuideWindow] = None

        # M-notice-popup (2026-09-01, plan.md A): tracks a currently-open
        # *warning* popup (ble_command_unacknowledged / ble_reconnect_failed)
        # so a later recovery event (reconnected / ack_recovered) can close
        # it -- see _dismiss_active_warning_popup(). One-shot advisories
        # (cooling_started_advisory) never populate this; there's no
        # recovery event to auto-dismiss them with.
        self._active_warning_popup: Optional[NoticePopup] = None

        # Event kind behind the text currently in status_panel's notice
        # label (None when empty), so preheat lifecycle events can clear a
        # preheat notice without wiping an unrelated one.
        self._notice_kind: Optional[str] = None

        self._closing = False
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self.after(_EVENT_POLL_INTERVAL_MS, self._drain_events)

    # --- device panel actions (submitted to the background loop) -----------

    def _on_scan_clicked(self) -> None:
        logger.info("User requested a BLE scan.")
        self.status_panel.clear_error()
        self.device_panel.set_scanning(True)
        self.worker.submit(self.bridge.scan())

    def _on_connect_clicked(self, device: DeviceInfo) -> None:
        logger.info("User requested connect to %s (%s)", device.name, device.address)
        self.status_panel.clear_error()
        self.worker.submit(self.bridge.connect(device.address))

    def _on_disconnect_clicked(self) -> None:
        logger.info("User requested disconnect.")
        self.worker.submit(self.bridge.disconnect())

    # --- emergency stop (M9-6, claude.md 8.5) ---------------------------------

    def _on_emergency_stop_clicked(self) -> None:
        """StatusPanel's on_emergency_stop callback.

        No confirmation dialog (deliberate -- claude.md 8.5: this is a
        safety device, immediate action is the point) and no direct call
        into RoasterBridge's command queue from this (UI) thread -- the
        public `bridge.emergency_stop()` coroutine is submitted onto the
        background AsyncWorker loop exactly like every other bridge
        action in this class, and the resulting status text (queued via
        the normal ControllerEvent -> ui_events -> _drain_events path)
        is what actually confirms "executed" to the user, satisfying the
        "실행 후 상태 표시" requirement without this handler needing to
        block on the future's result.
        """
        logger.warning("User activated EMERGENCY STOP.")
        self.status_panel.clear_error()
        self.worker.submit(self.bridge.emergency_stop())

    # --- stop cooling (M10-2, plan.md 3-2) ------------------------------------

    def _on_stop_cooling_clicked(self) -> None:
        """StatusPanel's on_stop_cooling callback.

        Same wiring pattern as emergency stop above: no confirmation
        dialog, no direct queue access from this (UI) thread -- the
        public `bridge.stop_cooling()` coroutine is submitted onto the
        background AsyncWorker loop, and the resulting HSTOP-only effect
        is only ever observed indirectly via the normal
        ControllerEvent -> ui_events -> _drain_events path (there is no
        dedicated "stop cooling succeeded" event distinct from the
        "cooling_complete"/session-state changes _handle_event already
        reacts to).
        """
        logger.info("User pressed Stop Cooling.")
        self.status_panel.clear_error()
        self.worker.submit(self.bridge.stop_cooling())

    # --- setup guide (M9-7) ---------------------------------------------------

    def _open_setup_guide(self) -> None:
        """Open the Artisan setup guide window.

        Rebuilt fresh on every click (any previous instance is destroyed
        first) rather than reused/lifted -- simplest way to guarantee the
        guide reflects the *current* UI language even if the user
        switched languages since it was last opened (ui/setup_guide.py
        does not subscribe to live language-change events itself).

        Reads the port straight off the running ArtisanWebSocketServer
        (not `self.settings.ws_port`) so the guide always reflects the
        port actually bound right now, matching claude.md 7.2/5's
        "브리지 화면에 표시된 포트" wording.
        """
        if self._setup_guide_window is not None and self._setup_guide_window.winfo_exists():
            self._setup_guide_window.destroy()
        self._setup_guide_window = SetupGuideWindow(
            self, translator=self.translator, port=self.bridge.ws_server.port
        )

    def _retranslate_guide_button(self, _language: str) -> None:
        self.guide_button.configure(text=self.translator.tr("settings.guide_open_button"))

    def _open_feedback_page(self) -> None:
        url = feedback_url(self.translator.language)
        try:
            if not webbrowser.open(url):
                logger.warning("No browser available to open %s", url)
        except Exception as exc:  # never let a browser failure crash the GUI
            logger.warning("Could not open %s: %s", url, exc)

    def _retranslate_feedback_button(self, _language: str) -> None:
        self.feedback_button.configure(text=self.translator.tr("settings.feedback_link"))
        self.feedback_tooltip.update_text(feedback_url(self.translator.language))

    def _retranslate_brand_label(self, _language: str) -> None:
        self.brand_label.configure(text=self.translator.tr("app.title"))

    # --- settings panel actions ----------------------------------------------

    def _on_language_change(self, language: str) -> None:
        self.settings.language = language
        save_settings(self.settings)
        self.translator.set_language(language)
        self.title(self.translator.tr("app.title"))

    def _on_theme_change(self, theme: str) -> None:
        self.settings.theme = theme
        save_settings(self.settings)
        apply_theme(theme)

    def _on_autoconnect_toggle(self, enabled: bool) -> None:
        self.settings.autoconnect_enabled = enabled
        save_settings(self.settings)
        logger.info("Autoconnect %s", "enabled" if enabled else "disabled")

    def _on_preheat_target_change(self, value: int) -> None:
        """SettingsPanel's on_preheat_target_change callback (M10-1,
        plan.md 3-2): persist the new target and push it into the
        already-running bridge live, via `bridge.set_preheat_target`, so
        a change made mid-session (not just on the next launch) actually
        takes effect for the next bare "PREHEAT" Artisan pushMessage.
        """
        self.settings.preheat_target_c = value
        save_settings(self.settings)
        logger.info("Preheat target changed to %sC", value)
        self.worker.submit(self.bridge.set_preheat_target(value))

    def _on_cooling_auto_stop_change(self, value: int) -> None:
        """SettingsPanel's on_cooling_auto_stop_change callback (M10-1,
        plan.md 3-2) -- same pattern as `_on_preheat_target_change` above,
        via `bridge.set_cooling_auto_stop`.
        """
        self.settings.cooling_auto_stop_c = value
        save_settings(self.settings)
        logger.info("Cooling auto-stop threshold changed to %sC", value)
        self.worker.submit(self.bridge.set_cooling_auto_stop(value))

    def _on_preheat_pre_alert_change(self, enabled: bool, delta: int) -> None:
        """SettingsPanel's on_preheat_pre_alert_change callback -- same
        pattern as the two above, via `bridge.set_preheat_pre_alert`."""
        self.settings.preheat_pre_alert_enabled = enabled
        self.settings.preheat_pre_alert_c = delta
        save_settings(self.settings)
        logger.info("Preheat pre-alert %s, %sC before target", "on" if enabled else "off", delta)
        self.worker.submit(self.bridge.set_preheat_pre_alert(enabled, delta))

    # --- Core -> UI event drain (claude.md thread-safety pattern) -----------

    def _drain_events(self) -> None:
        while True:
            try:
                event = self.ui_events.get_nowait()
            except queue.Empty:
                break
            self._handle_event(event)
        self.after(_EVENT_POLL_INTERVAL_MS, self._drain_events)

    def _handle_event(self, event: ControllerEvent) -> None:
        if event.kind == "scan_result":
            self.device_panel.set_devices(event.devices or [])
        elif event.kind == "connected":
            self.status_panel.set_connected(True)
            self.device_panel.set_connected(True)
            if event.message:
                self.settings.remember_device(event.message)
                save_settings(self.settings)
        elif event.kind == "disconnected":
            self.status_panel.set_connected(False)
            self.device_panel.set_connected(False)
        elif event.kind == "reconnected":
            # M12 (claude.md 8.3): the vendor-app-equivalent "재연결 성공
            # 시 현재 상태를 사용자에게 확인시킨다" requirement -- a plain
            # kind="connected" event already exists for a fresh manual
            # connect (and does its own remember_device/save_settings
            # bookkeeping there), but firing that same notice on every
            # ordinary connect would be noise; this is the distinct
            # "we recovered mid-roast" case, which deserves an explicit
            # confirmation the user might otherwise miss.
            #
            # M-notice-popup (2026-09-01, plan.md D): this used to only
            # update the quiet notice_label and never cleared a still-open
            # "재연결 시도 중"/"재연결 실패" error -- a real gap (found while
            # designing the ack-detection recovery signal below, which
            # needed the exact same pattern). `clear_error()` +
            # `_dismiss_active_warning_popup()` close that regardless of
            # which warning (if any) is still showing.
            self.status_panel.set_connected(True)
            self.device_panel.set_connected(True)
            self.status_panel.clear_error()
            self._dismiss_active_warning_popup()
            self._show_popup_with_sound(
                self.translator.tr("popup.reconnected_title"),
                self.translator.tr("popup.reconnected_body"),
            )
        elif event.kind == "ack_recovered":
            # M-ack-detection (2026-09-01, plan.md C): the mirror-image
            # recovery signal to "reconnected" above, but for a connection
            # that never actually dropped -- a HEAT/DRAW/DRUM ack arrived
            # again after enough consecutive misses had latched a warning.
            # Deliberately reuses the same "reconnected" wording/pattern
            # (user request: keep this simple, one consistent recovery
            # story) rather than inventing separate copy.
            self._dismiss_active_warning_popup()
            self._show_popup_with_sound(
                self.translator.tr("popup.reconnected_title"),
                self.translator.tr("popup.reconnected_body"),
            )
        elif event.kind == "cooling_started_advisory":
            # M-notice-popup (2026-09-01, plan.md B): fired from the single
            # shared cooling-start entry point (core/bridge.py's
            # _send_hstop_sequence) regardless of which safety trigger
            # caused it (DROP/OFF/overheat/Artisan-lost/emergency stop) --
            # the software cannot confirm the roaster actually started
            # cooling (claude.md 12.3), so this tells the user to verify by
            # ear and how to self-recover if it didn't. One-shot: no
            # recovery event exists for this, so it's never tracked in
            # _active_warning_popup.
            self._show_popup_with_sound(
                self.translator.tr("popup.cooling_started_title"),
                self.translator.tr("popup.cooling_started_body"),
            )
        elif event.kind == "error" and event.code == "ble_command_unacknowledged":
            # M-ack-detection (plan.md C): deliberately a popup, not the
            # quiet error_label -- see NoticePopup's docstring for why.
            self._active_warning_popup = self._show_popup_with_sound(
                self.translator.tr("popup.connection_issue_title"),
                self.translator.tr("popup.connection_issue_body"),
            )
        elif event.kind == "error" and event.code == "ble_reconnecting":
            # M-notice-popup follow-up (2026-09-01, real-hardware feedback):
            # this used to fall through to the generic `elif event.kind ==
            # "error":` branch below and only update the quiet error_label
            # -- easy to miss compared to every other connection-state
            # signal (reconnected/ack_recovered/ble_reconnect_failed all
            # already got the popup treatment). Tracked in
            # _active_warning_popup like the other warnings so a
            # "reconnected" event auto-dismisses it via
            # _dismiss_active_warning_popup().
            self._active_warning_popup = self._show_popup_with_sound(
                self.translator.tr("popup.reconnecting_title"),
                self.translator.tr("error.ble_reconnecting", target=event.message),
                system_beep=True,
            )
        elif event.kind == "error" and event.code == "ble_reconnect_failed":
            # M-notice-popup (plan.md D): upgraded from the quiet
            # error_label to a popup -- this is the "power off the roaster
            # yourself" case (claude.md 8.3), at least as safety-critical
            # as the ack-unacknowledged warning above. Body text unchanged
            # (existing error.ble_reconnect_failed template already says
            # everything needed); only the *presentation* changes.
            self._active_warning_popup = self._show_popup_with_sound(
                self.translator.tr("popup.ble_reconnect_failed_title"),
                self.translator.tr("error.ble_reconnect_failed"),
            )
        elif event.kind == "error":
            self._show_translated_error(event)
        elif event.kind == "temperature":
            self.status_panel.update_reading(self.bridge.state.et, self.bridge.state.bt)
        elif event.kind == "server_started":
            self.status_panel.set_server_running(True, event.message)
        elif event.kind == "server_stopped":
            self.status_panel.set_server_running(False)
        elif event.kind == "auto_cooling":
            # M11 (plan.md 3-3): this log line names the safety net's
            # *effect* (a cooling cycle was forced) -- the actual wire
            # command it sends is COTIME, not the literal "COOLING" this
            # used to say (see claude.md 10).
            logger.info("Roaster safety net forced a cooling cycle (Artisan sent %s).", event.message)
        elif event.kind == "preheat_target_reached":
            self._show_notice_with_sound(
                self.translator.tr("notice.preheat_target_reached", target=event.message),
                kind=event.kind,
            )
        elif event.kind == "preheat_pre_alert":
            # message is the threshold temperature (target - N) the ET just
            # reached; N comes from the same setting the bridge was given.
            self._show_notice_with_sound(
                self.translator.tr(
                    "notice.preheat_pre_alert",
                    n=self.settings.preheat_pre_alert_c,
                    temp=event.message,
                ),
                kind=event.kind,
                play=sound.notify_pre_alert,
            )
        elif event.kind in ("roast_started", "preheat_started", "preheat_ended"):
            self._clear_preheat_notice()
        elif event.kind == "cooling_complete":
            self._show_notice_with_sound(self.translator.tr("notice.cooling_complete"), kind=event.kind)
        else:
            logger.debug("Unhandled UI event kind=%s", event.kind)

    def _clear_preheat_notice(self) -> None:
        """Clear the notice label only if it currently shows a preheat
        notice (target reached / pre-alert) -- see _PREHEAT_NOTICE_KINDS."""
        if self._notice_kind in _PREHEAT_NOTICE_KINDS:
            self.status_panel.clear_notice()
            self._notice_kind = None

    def _show_notice_with_sound(
        self, text: str, *, kind: Optional[str] = None, play: Optional[Callable[[], bool]] = None
    ) -> None:
        """Shared handler for M10-1's two "good news" events (preheat
        target reached, cooling finished): show the translated text in
        StatusPanel's notice label (never error_label -- see its own
        docstring) and play a best-effort notification sound.

        `sound.notify()` (utils/sound.py) tries Windows' winsound first
        and returns False on any failure (no audio device, non-Windows,
        etc.) -- exactly the case this module owns the documented
        fallback for: `self.bell()`, customtkinter/Tk's own built-in bell,
        which works cross-platform with no extra dependency. Called via
        the module-level `sound` object (not a bare `from ... import
        notify`) so tests can monkeypatch `sandbox_bridge.utils.sound.notify`
        and have this method see the replacement.

        `kind` is the event kind behind the notice, remembered in
        `_notice_kind` for `_clear_preheat_notice`. `play` overrides the
        sound function (the pre-alert uses `sound.notify_pre_alert`); it
        defaults to `sound.notify`, looked up at call time for the same
        monkeypatching reason as above.
        """
        self.status_panel.show_notice(text)
        self._notice_kind = kind
        player = play if play is not None else sound.notify
        if not player():
            self.bell()

    def _show_popup_with_sound(self, title: str, text: str, *, system_beep: bool = False) -> NoticePopup:
        """M-notice-popup (2026-09-01, plan.md A): the safety-relevant
        counterpart to `_show_notice_with_sound` above -- an actual pop-up
        window instead of a label a user staring at the physical roaster,
        not this GUI, could easily miss. Same sound-then-bell-fallback
        logic, factored out so every call site (cooling started, ack
        unacknowledged, reconnect failed, reconnected/ack recovered,
        reconnecting) stays one line.

        `system_beep` (2026-09-01, real-hardware feedback): the plain OS
        ding (sound.notify_system_beep()) instead of the bundled custom
        ringtone (sound.notify()) -- reserved for the "BLE disconnected,
        retrying" popup so it doesn't share a tone with the "good news"
        popups (reconnected/cooling started/ack recovered).
        """
        popup = NoticePopup(self, title, text, self.translator.tr("popup.ok_button"))
        played = sound.notify_system_beep() if system_beep else sound.notify()
        if not played:
            self.bell()
        return popup

    def _dismiss_active_warning_popup(self) -> None:
        """Close whatever warning popup is currently tracked in
        `_active_warning_popup`, if any -- a no-op if there isn't one, or
        if the user already closed it themselves (NoticePopup.dismiss_if_open
        checks `winfo_exists()` first, and this also swallows any stray
        Tcl error from a widget mid-teardown, matching ui/tooltip.py's own
        defensive pattern for the same reason).
        """
        if self._active_warning_popup is None:
            return
        try:
            self._active_warning_popup.dismiss_if_open()
        except Exception:
            pass
        self._active_warning_popup = None

    def _show_translated_error(self, event: ControllerEvent) -> None:
        """Render an "error" event's message in the currently selected UI
        language when it carries a recognized `code`.

        M9-6 refactor: this used to be a per-code if/elif chain (M7's
        original bluetooth_unavailable/ws_port_in_use cases only) -- which
        meant a later code could have a perfectly good `error.{code}` key
        already defined in ko.py/en.py (M9-4's "overheat_emergency", M9-5's
        "artisan_lost_safety_cooling") and *still* never get shown,
        because nobody had also remembered to add a matching elif branch
        here. Now any `code` is looked up generically via `error.{code}`;
        `port=event.message` and `target=event.message` are both passed
        as candidate kwargs for every lookup, since between them they
        cover every placeholder any current error template uses
        ("ws_port_in_use"'s "{port}", M10-1's "preheat_timeout"'s
        "{target}") -- str.format() silently ignores a kwarg a template
        doesn't reference, so passing both is harmless for every other
        template regardless of which placeholder (if any) it actually
        uses. A code with no matching i18n key -- Translator.tr's
        documented "[[key]]" miss marker -- or an event with no code at
        all falls back to showing the raw `event.message`, exactly as
        before.
        """
        if event.code:
            key = f"error.{event.code}"
            translated = self.translator.tr(key, port=event.message, target=event.message)
            if translated != f"[[{key}]]":
                self.status_panel.show_error(translated)
                return
        self.status_panel.show_error(event.message)

    # --- shutdown --------------------------------------------------------------

    def _on_close(self) -> None:
        """Graceful exit (review-board requirement, M7): explicitly
        disconnect BLE and stop the Artisan server via bridge.shutdown()
        (submitted onto the background loop), *then* stop the background
        AsyncWorker loop/thread, and only then destroy the Tk window --
        in that order, so nothing is left dangling (a live BLE
        connection, a bound socket, a running thread) when the process
        exits. Guarded by `_closing` so a second WM_DELETE_WINDOW/close
        call (however it might be triggered) is a safe no-op rather than
        re-running teardown against already-torn-down state.
        """
        if self._closing:
            return
        self._closing = True

        logger.info("Shutdown requested: disconnecting BLE and stopping the Artisan server...")
        future = self.worker.submit(self.bridge.shutdown())
        try:
            future.result(timeout=3)
            logger.info("Bridge shutdown complete (BLE disconnected, websocket server stopped).")
        except Exception:
            logger.exception(
                "Bridge shutdown did not complete cleanly within the timeout; "
                "continuing with process exit anyway."
            )

        self.worker.stop()
        logger.info("Shutdown complete.")
        self.destroy()
