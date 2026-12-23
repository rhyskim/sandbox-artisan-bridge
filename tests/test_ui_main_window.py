"""End-to-end GUI test: MainWindow wired to a real AsyncWorker and
RoasterBridge (a real Artisan websocket server on a scratch port), with
BLE scanning mocked out (already covered by tests/test_ble_controller.py
and tests/test_bridge.py -- no need for a 5s real scan / hardware
dependency here). This is the permanent, pytest-run version of the
manual interactive smoke test used to validate M5/M6.

Since M6, MainWindow no longer builds its own Settings/AsyncWorker/
RoasterBridge (that's app.py's job -- see tests/test_app.py for the
wiring-order tests) -- it takes them as constructor arguments, so this
test builds them the same way app.py would and passes them in directly.

Consolidated into a single ordered test function rather than one
MainWindow per test case: constructing a MainWindow means constructing a
brand new Tcl/Tk interpreter (MainWindow subclasses ctk.CTk directly),
and this environment showed occasional Tcl-library-sourcing flakiness
under rapid repeated interpreter creation. One interpreter for the whole
file -- exercised through several ordered stages -- avoids that churn
while still covering the same behavior.
"""

import queue
import sys
import time

import sandbox_bridge.core.bridge as bridge_module
import sandbox_bridge.ui.main_window as main_window_module
from sandbox_bridge.async_worker import AsyncWorker
from sandbox_bridge.config.settings import Settings
from sandbox_bridge.core.bridge import RoasterBridge
from sandbox_bridge.core.models import DeviceInfo
from sandbox_bridge.ui.main_window import MainWindow
from sandbox_bridge.ui.notice_popup import NoticePopup
from sandbox_bridge.ui.theme import WINDOWS_UI_FONT

_FORBIDDEN_SUBSTRINGS = ("heat", "fan", "drum", "preheat", "cooling")


def _pump(window, seconds: float, step: float = 0.03) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        window.update()
        time.sleep(step)


def _walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from _walk(child)


def _within_ignored(widget, ignore_widgets) -> bool:
    # Same path-prefix matching as tests/test_ui_panels.py's helper of the
    # same name -- a CTkLabel/CTkButton's displayed text actually lives on
    # an internal child widget with a nested Tk pathname, not on the
    # Python object itself.
    path = str(widget)
    return any(path == str(iw) or path.startswith(str(iw) + ".") for iw in ignore_widgets)


def test_main_window_end_to_end(monkeypatch):
    async def fake_scan_for_devices(timeout=5.0):
        return [DeviceInfo(address="AA:BB:CC:DD:EE:FF", name="Sandbox R1")]

    monkeypatch.setattr(bridge_module, "scan_for_devices", fake_scan_for_devices)

    # Isolate settings persistence: never touch the real
    # ~/.sandbox_bridge/settings.json.
    saved = []
    monkeypatch.setattr(main_window_module, "save_settings", saved.append)

    # Built the same way app.py builds them -- a scratch port keeps this
    # isolated from the real ~/.sandbox_bridge/settings.json and from any
    # other test's websocket server.
    settings = Settings(ws_port=8321)
    ui_events = queue.Queue()
    worker = AsyncWorker()
    worker.start()
    bridge = RoasterBridge(ui_events, ws_port=settings.ws_port)
    worker.submit(bridge.start_server())

    window = MainWindow(settings=settings, worker=worker, bridge=bridge, ui_events=ui_events)
    window.withdraw()
    try:
        _pump(window, 0.3)

        # --- Korean-capable UI font reaches real widgets (images/bug_1.png) ---
        if sys.platform == "win32":
            assert window.brand_label.cget("font").cget("family") == WINDOWS_UI_FONT
            assert window.guide_button.cget("font").cget("family") == WINDOWS_UI_FONT

        # --- structural: no manual roaster control widgets anywhere ---
        for w in _walk(window):
            assert "scale" not in w.winfo_class().lower()
            try:
                raw_text = str(w.cget("text"))
            except Exception:
                continue
            assert raw_text.strip() != "LIGHT"
            lowered = raw_text.lower()
            for bad in _FORBIDDEN_SUBSTRINGS:
                assert bad not in lowered

        # --- Artisan websocket server started on the configured port ---
        _pump(window, 0.3)
        assert "8321" in window.status_panel.server_indicator.cget("text")

        # --- scan populates the device dropdown ---
        window._on_scan_clicked()
        _pump(window, 1.0)
        assert window.device_panel.device_menu.get() == "Sandbox R1  [AA:BB:CC:DD:EE:FF]"

        # --- autoconnect toggle persists via settings.py ---
        window.settings_panel.autoconnect_switch.deselect()
        window.settings_panel._handle_autoconnect_toggled()
        assert window.settings.autoconnect_enabled is False
        assert saved[-1].autoconnect_enabled is False

        # --- language switch updates title, labels, and tooltip text ---
        window.settings_panel._handle_language_selected("English")
        assert window.translator.language == "en"
        assert window.device_panel.scan_button.cget("text") == "Scan for Devices"
        assert "Sandbox roaster" in window.settings_panel.autoconnect_tooltip.text

        # --- feedback link: underlined, retranslated, opens the per-language URL ---
        opened = []
        monkeypatch.setattr(main_window_module.webbrowser, "open", opened.append)
        assert window.feedback_button.cget("text") == "Feedback & updates ↗"
        assert window.feedback_button.cget("font").cget("underline")
        window.feedback_button.invoke()
        assert opened[-1] == "https://roastlink.rhyskim.workers.dev/en/updates/#feedback"
        assert opened[-1] in window.feedback_tooltip.text
        window.settings_panel._handle_language_selected("한국어")
        assert window.translator.language == "ko"
        assert "제보" in window.feedback_button.cget("text")
        window.feedback_button.invoke()
        assert opened[-1] == "https://roastlink.rhyskim.workers.dev/ko/updates/#feedback"
        window.settings_panel._handle_language_selected("English")
        assert window.translator.language == "en"

        # --- circular help icon (review-board polish request) ---
        help_icon = window.settings_panel.help_icon
        assert help_icon.cget("text") == "?"
        assert help_icon.cget("width") == help_icon.cget("height")
        assert help_icon.cget("corner_radius") == help_icon.cget("width") // 2

        # --- M9-7: setup guide opens from the main window, shows the real
        # port, and is rebuilt (not reused) so a stale-language instance
        # from before the switch to English above can never be shown ---
        window._open_setup_guide()
        _pump(window, 0.2)
        from sandbox_bridge.ui.setup_guide import SetupGuideWindow

        guide = window._setup_guide_window
        assert isinstance(guide, SetupGuideWindow)
        assert guide.title() == "Artisan Setup Guide"  # English, per the switch above
        assert guide.air_row.command == 'send({{ "pushMessage": "DRAW {}" }})'
        guide.destroy()

        # --- M9-6: emergency stop button -- real worker/bridge, no manual
        # confirmation dialog, and its effect is observable end-to-end via
        # the normal Core -> ui_events -> _drain_events path (the exact
        # BLE command sequence PREHEAT_STOP -> HSTOP -> COTIME is already
        # unit-tested directly against RoasterBridge in test_bridge.py) ---
        window.status_panel.clear_error()
        window._on_emergency_stop_clicked()
        _pump(window, 0.5)
        assert window.status_panel.error_label.cget("text") == window.translator.tr(
            "error.emergency_stop_activated"
        )
        # M-notice-popup (2026-09-01): emergency_stop() also routes through
        # _send_hstop_sequence(also_cool=True), which now fires the
        # cooling-started advisory popup for every cooling-start path,
        # including this one -- destroy it before the structural sweep
        # below, which (correctly) does not exempt its "fan" wording the
        # way it exempts the persistent error_label prose.
        for w in list(_walk(window)):  # materialize first -- destroying mid-walk breaks the generator
            if isinstance(w, NoticePopup) and w.winfo_exists():
                w.destroy()

        # --- structural sweep, once more, after the emergency-stop status
        # message is showing: still no Scale/slider widgets and no bare
        # control-labeled button anywhere -- the safety message's own
        # prose (which legitimately says "preheat"/"cool-down") is the
        # one label excluded from the substring pass, matching M9-6's
        # narrowed (but not weakened) version of this check in
        # tests/test_ui_panels.py. M10 adds three more deliberate, named
        # exceptions now that the UI is in English: the "Stop Cooling"
        # safety button (same exception class as emergency stop, plan.md
        # 3-2/M10-2) and the two new settings-panel entry labels
        # ("Preheat Target (°C)" / "Cooling Auto-Stop Temp (°C)",
        # M10-1) -- legitimate configuration labels, not manual roaster
        # control widgets (there is still no Scale/slider anywhere,
        # which remains this sweep's real, unweakened intent) ---
        ignored_widgets = {
            window.status_panel.error_label,
            window.status_panel.stop_cooling_button,
            window.settings_panel.preheat_target_label,
            window.settings_panel.cooling_auto_stop_label,
            # "Preheat Early Alert (°C)": a settings label, same class of
            # exception as the two entry labels above.
            window.settings_panel.preheat_pre_alert_label,
        }
        for w in _walk(window):
            assert "scale" not in w.winfo_class().lower()
            if _within_ignored(w, ignored_widgets):
                continue
            try:
                raw_text = str(w.cget("text"))
            except Exception:
                continue
            assert raw_text.strip() != "LIGHT"
            lowered = raw_text.lower()
            for bad in _FORBIDDEN_SUBSTRINGS:
                assert bad not in lowered

        # --- M10-2: "Stop Cooling" button submits bridge.stop_cooling() ---
        # (run after the structural sweep above, deliberately -- like the
        # emergency-stop status text right before it, this legitimately
        # puts "cooling"/"preheat" wording on screen via the notice label)
        window._on_stop_cooling_clicked()
        _pump(window, 0.3)
        # Not connected to any real roaster in this test, so there's
        # nothing to observe on the wire -- this just confirms the click
        # reaches _on_stop_cooling_clicked -> bridge.stop_cooling() without
        # raising (the actual HSTOP-only sequencing is unit-tested
        # directly against RoasterBridge in test_bridge.py).

        # --- M10-1: settings-panel numeric entries wire through to the
        # bridge and persist via save_settings ---
        window.settings_panel.preheat_target_entry.delete(0, "end")
        window.settings_panel.preheat_target_entry.insert(0, "185")
        window.settings_panel._handle_preheat_target_commit()
        _pump(window, 0.2)
        assert window.settings.preheat_target_c == 185
        assert saved[-1].preheat_target_c == 185
        assert window.bridge.preheat_target_c == 185

        window.settings_panel.cooling_auto_stop_entry.delete(0, "end")
        window.settings_panel.cooling_auto_stop_entry.insert(0, "42")
        window.settings_panel._handle_cooling_auto_stop_commit()
        _pump(window, 0.2)
        assert window.settings.cooling_auto_stop_c == 42
        assert saved[-1].cooling_auto_stop_c == 42
        assert window.bridge.cooling_auto_stop_c == 42

        # --- M10-1: preheat_target_reached / cooling_complete events show
        # a notice (not an error) and fall back to Tk's own bell() when
        # sound.notify() reports no audio was actually played ---
        import sandbox_bridge.ui.main_window as _main_window_module
        from sandbox_bridge.core.models import ControllerEvent

        bell_calls = []
        window.bell = lambda: bell_calls.append(True)  # instance override
        monkeypatch.setattr(_main_window_module.sound, "notify", lambda: False)

        window.status_panel.clear_notice()
        window._handle_event(ControllerEvent(kind="preheat_target_reached", message="185"))
        assert "185" in window.status_panel.notice_label.cget("text")
        assert bell_calls == [True]

        bell_calls.clear()
        monkeypatch.setattr(_main_window_module.sound, "notify", lambda: True)
        window.status_panel.clear_notice()
        window._handle_event(ControllerEvent(kind="cooling_complete", message="BT=48"))
        assert window.status_panel.notice_label.cget("text") == window.translator.tr(
            "notice.cooling_complete"
        )
        assert bell_calls == []  # notify() reported success -- no bell() fallback needed

        # --- the "preheat target reached" notice goes away on CHARGE
        # (roast_started) and when the next preheat starts, and can come
        # back on the next completion -- but a cooling_complete notice is
        # not a preheat notice and survives both ---
        def notice_text():
            return window.status_panel.notice_label.cget("text")

        window._handle_event(ControllerEvent(kind="preheat_target_reached", message="200"))
        assert "200" in notice_text()
        window._handle_event(ControllerEvent(kind="roast_started"))
        assert notice_text() == ""

        window._handle_event(ControllerEvent(kind="preheat_target_reached", message="205"))
        assert "205" in notice_text()  # reappears on the next batch's completion
        window._handle_event(ControllerEvent(kind="preheat_started", message="205"))
        assert notice_text() == ""

        window._handle_event(ControllerEvent(kind="cooling_complete", message="BT=48"))
        window._handle_event(ControllerEvent(kind="roast_started"))
        window._handle_event(ControllerEvent(kind="preheat_started", message="200"))
        assert notice_text() == window.translator.tr("notice.cooling_complete")
        window.status_panel.clear_notice()

        # --- a preheat that ends without CHARGE (PREHEAT_STOP, emergency
        # stop, timeout, disconnect) must not leave "load the beans" up ---
        window._handle_event(ControllerEvent(kind="preheat_target_reached", message="200"))
        assert "200" in notice_text()
        window._handle_event(ControllerEvent(kind="preheat_ended"))
        assert notice_text() == ""
        window._handle_event(ControllerEvent(kind="cooling_complete", message="BT=48"))
        window._handle_event(ControllerEvent(kind="preheat_ended"))
        assert notice_text() == window.translator.tr("notice.cooling_complete")
        window.status_panel.clear_notice()

        # --- preheat pre-alert: notice text + its own sound function (bell
        # fallback when it plays nothing), and it's a preheat notice, so
        # CHARGE clears it ---
        def unexpected_notify():
            raise AssertionError("pre-alert must use notify_pre_alert(), not notify()")

        pre_alert_sounds = []
        monkeypatch.setattr(
            _main_window_module.sound, "notify_pre_alert", lambda: pre_alert_sounds.append(True) or True
        )
        monkeypatch.setattr(_main_window_module.sound, "notify", unexpected_notify)

        bell_calls.clear()
        window._handle_event(ControllerEvent(kind="preheat_pre_alert", message="175"))
        assert notice_text() == window.translator.tr(
            "notice.preheat_pre_alert", n=window.settings.preheat_pre_alert_c, temp="175"
        )
        assert "175" in notice_text()
        assert pre_alert_sounds == [True]
        assert bell_calls == []
        window._handle_event(ControllerEvent(kind="roast_started"))
        assert notice_text() == ""

        monkeypatch.setattr(_main_window_module.sound, "notify_pre_alert", lambda: False)
        window._handle_event(ControllerEvent(kind="preheat_pre_alert", message="175"))
        assert bell_calls == [True]  # no sound played -> Tk bell() fallback
        window._handle_event(ControllerEvent(kind="preheat_started", message="185"))
        assert notice_text() == ""
        monkeypatch.setattr(_main_window_module.sound, "notify", lambda: True)

        # --- preheat pre-alert settings wire through to settings.json and
        # the running bridge's controller ---
        panel = window.settings_panel
        panel.preheat_pre_alert_entry.delete(0, "end")
        panel.preheat_pre_alert_entry.insert(0, "20")
        panel._handle_preheat_pre_alert_commit()
        _pump(window, 0.2)
        assert window.settings.preheat_pre_alert_c == 20
        assert saved[-1].preheat_pre_alert_c == 20
        assert window.bridge.controller.preheat_pre_alert_c == 20
        assert "165" in panel.preheat_pre_alert_helper.cget("text")  # 185 - 20

        panel.preheat_pre_alert_switch.deselect()
        panel._handle_preheat_pre_alert_toggled()
        _pump(window, 0.2)
        assert window.settings.preheat_pre_alert_enabled is False
        assert saved[-1].preheat_pre_alert_enabled is False
        assert window.bridge.controller.preheat_pre_alert_enabled is False
        panel.preheat_pre_alert_switch.select()
        panel._handle_preheat_pre_alert_toggled()
        _pump(window, 0.2)
        assert window.bridge.controller.preheat_pre_alert_enabled is True

        # --- M-notice-popup (2026-09-01): a successful mid-roast
        # auto-reconnect (kind="reconnected") flips the connected
        # indicators back on, clears any stale connection-warning popup,
        # and shows an explicit confirmation *popup* (claude.md 8.3's
        # "재연결 성공 시 현재 상태를 사용자에게 확인시킨다"), distinct from a
        # silent kind="connected" ---
        window.status_panel.set_connected(False)
        window._handle_event(ControllerEvent(kind="reconnected", message="AA:BB:CC:DD:EE:FF"))
        assert window.status_panel._connected is True
        assert window._active_warning_popup is None  # nothing was open -- clean no-op
        # the popup this just opened is still the most recent Toplevel;
        # find it via the window tree rather than a return value (the
        # event handler doesn't hand one back).
        reconnected_popups = [w for w in _walk(window) if isinstance(w, NoticePopup)]
        assert len(reconnected_popups) == 1
        assert reconnected_popups[0].message == window.translator.tr("popup.reconnected_body")
        reconnected_popups[0].destroy()

        # --- M-notice-popup follow-up (2026-09-01, real-hardware feedback):
        # "reconnecting" is now also upgraded to a tracked warning popup --
        # it used to only update the quiet error_label, which was too easy
        # to miss compared to every other connection-state signal. ---
        window._handle_event(
            ControllerEvent(kind="error", code="ble_reconnecting", message="30")
        )
        assert window._active_warning_popup is not None
        assert window._active_warning_popup.title_text == window.translator.tr(
            "popup.reconnecting_title"
        )
        assert window._active_warning_popup.message == window.translator.tr(
            "error.ble_reconnecting", target="30"
        )
        assert "unexpected_disconnect" not in window._active_warning_popup.message
        window._active_warning_popup.destroy()

        # --- M-notice-popup: "reconnect failed" is upgraded from the quiet
        # error_label to a tracked warning popup (claude.md 8.3's "power the
        # roaster off yourself" case is at least as safety-critical as the
        # ack-unacknowledged warning below) ---
        window._handle_event(
            ControllerEvent(kind="error", code="ble_reconnect_failed", message="AA:BB:CC:DD:EE:FF")
        )
        assert window._active_warning_popup is not None
        assert window._active_warning_popup.message == window.translator.tr(
            "error.ble_reconnect_failed"
        )
        failed_popup = window._active_warning_popup

        # A later "reconnected" must close that still-open warning popup
        # automatically -- exactly the behavior requested for the
        # ack-unacknowledged/ack-recovered pair below, exercised here first
        # since ble_reconnect_failed already populates _active_warning_popup.
        window._handle_event(ControllerEvent(kind="reconnected", message="AA:BB:CC:DD:EE:FF"))
        assert not failed_popup.winfo_exists()  # auto-dismissed (winfo_exists() returns 0/1, not bool)
        assert window._active_warning_popup is None
        for w in list(_walk(window)):  # materialize first -- destroying mid-walk breaks the generator
            if isinstance(w, NoticePopup) and w.winfo_exists():
                w.destroy()  # tidy up the fresh "reconnected" confirmation popup

        # --- M-notice-popup: dismissing an already-user-closed warning
        # popup must never raise (the user may have clicked its own OK
        # button before the recovery event arrives) ---
        window._handle_event(
            ControllerEvent(kind="error", code="ble_reconnect_failed", message="AA:BB:CC:DD:EE:FF")
        )
        stale_popup = window._active_warning_popup
        stale_popup.destroy()  # simulate the user closing it themselves
        window._dismiss_active_warning_popup()  # must not raise
        assert window._active_warning_popup is None

        # --- M-ack-detection (2026-09-01, plan.md C): an unacknowledged-
        # command warning is also a tracked popup, and a later "ack
        # recovered" event dismisses it and shows the same reconnected-style
        # confirmation (user request: one consistent recovery story) ---
        window._handle_event(ControllerEvent(kind="error", code="ble_command_unacknowledged"))
        assert window._active_warning_popup is not None
        assert window._active_warning_popup.message == window.translator.tr(
            "popup.connection_issue_body"
        )
        unacked_popup = window._active_warning_popup

        window._handle_event(ControllerEvent(kind="ack_recovered"))
        assert not unacked_popup.winfo_exists()
        assert window._active_warning_popup is None
        for w in list(_walk(window)):  # materialize first -- destroying mid-walk breaks the generator
            if isinstance(w, NoticePopup) and w.winfo_exists():
                w.destroy()

        # --- M-notice-popup (plan.md B): cooling_started_advisory is a
        # one-shot popup -- not tracked in _active_warning_popup, since
        # there's no recovery event to auto-dismiss it with ---
        window._handle_event(ControllerEvent(kind="cooling_started_advisory"))
        assert window._active_warning_popup is None
        advisory_popups = [w for w in _walk(window) if isinstance(w, NoticePopup)]
        assert len(advisory_popups) == 1
        assert advisory_popups[0].message == window.translator.tr("popup.cooling_started_body")
        advisory_popups[0].destroy()

        # --- regression guard: "error.preheat_timeout"'s i18n template
        # uses a "{target}" placeholder, while _show_translated_error used
        # to only ever pass a "port=" kwarg -- str.format(port=...) on a
        # template referencing "{target}" raises KeyError, which used to
        # mean a real preheat timeout would crash rendering its own error
        # message instead of showing it. Passing both port= and target=
        # (this milestone's fix) must handle this without raising.
        window.status_panel.clear_error()
        window._handle_event(
            ControllerEvent(kind="error", code="preheat_timeout", message="185")
        )
        assert window.status_panel.error_label.cget("text") == window.translator.tr(
            "error.preheat_timeout", target="185"
        )
    finally:
        window._on_close()
        # This test is the only one in the suite that spins up a real
        # background thread + bound socket (AsyncWorker/websockets.serve)
        # alongside a Tk interpreter. Empirically, a subsequent test file
        # creating its own fresh CTk() immediately after this one's
        # teardown intermittently failed to source Tcl's own library
        # files (confirmed present on disk -- see plan.md's M5 notes) --
        # consistent with a brief burst of OS-level contention (socket
        # teardown / AV scanning of the just-exited thread) rather than
        # anything wrong in this app's shutdown logic. A short settle
        # delay here eliminates it in practice.
        time.sleep(1.0)
