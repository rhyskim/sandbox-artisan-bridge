"""English UI strings.

Keep this dict's key set identical to ko.py -- tests/test_i18n.py enforces
that both language modules define exactly the same keys.
"""

STRINGS = {
    "app.title": "RoastLink",

    "status.disconnected": "Disconnected",
    "status.scanning": "Scanning for devices...",
    "status.connecting": "Connecting...",
    "status.connected": "Connected",
    "status.error": "Error",

    "status.et_label": "Environment Temp (ET)",
    "status.bt_label": "Bean Temp (BT)",
    "status.server_label": "Artisan Server",
    "status.server_running": "Running (port {port})",
    "status.server_stopped": "Stopped",

    "device.scan_button": "Scan for Devices",
    "device.connect_button": "Connect",
    "device.disconnect_button": "Disconnect",
    "device.empty_list": "No devices found",
    "device.scan_failed": "Device scan failed. Check that Bluetooth is turned on.",

    "settings.title": "Settings",
    "settings.language_label": "Language",
    "settings.theme_label": "Theme",
    "settings.theme_light": "Light",
    "settings.theme_dark": "Dark",
    "settings.autoconnect_label": "Enable Auto-Connect",
    "settings.autoconnect_help": (
        "When enabled, the app automatically scans and connects to your previously "
        "paired Sandbox roaster upon startup, saving you from clicking 'Scan' every time."
    ),
    "settings.guide_open_button": "Open Artisan Setup Guide",
    "settings.feedback_link": "Feedback & updates ↗",
    "settings.preheat_target_label": "Preheat Target (°C)",
    "settings.cooling_auto_stop_label": "Cooling Auto-Stop Temp (°C)",
    "settings.preheat_pre_alert_label": "Preheat Early Alert (°C)",
    "settings.preheat_pre_alert_helper": "Alerts you at {temp}°C.",
    "settings.preheat_pre_alert_off": "Alert off",

    "status.emergency_stop_button": "EMERGENCY STOP",
    "status.stop_cooling_button": "STOP COOLING",

    "notice.preheat_target_reached": (
        "Preheat target ({target}°C) reached -- load the beans and press CHARGE."
    ),
    "notice.preheat_pre_alert": (
        "About {n}°C left to the target ({temp}°C reached) -- get ready to load the beans."
    ),
    "notice.cooling_complete": "Cooling finished and stopped automatically.",

    "error.ble_disconnected": "Lost connection to the roaster.",
    "error.ble_reconnecting": (
        "⚠ Unexpectedly lost connection to the roaster. Retrying automatically "
        "for {target} seconds. Please check the roaster's power and distance."
    ),
    "error.ble_reconnect_failed": (
        "Automatic reconnection failed -- the roaster can no longer be "
        "controlled via Artisan or this bridge. This is most likely the "
        "roaster's own Bluetooth problem, not the bridge -- please turn the "
        "roaster off directly to stop it safely."
    ),
    "error.ws_port_in_use": (
        "Websocket port {port} is already in use by another program. "
        "Use a different port or close the conflicting program."
    ),
    "error.bluetooth_unavailable": (
        "Bluetooth is unavailable. Check that Bluetooth is turned on "
        "and this app has Bluetooth permission."
    ),
    "error.overheat_emergency": (
        "Emergency stop: temperature reached 250C or above. "
        "Check the roaster immediately (a stop + cooling command was sent)."
    ),
    "error.artisan_lost_safety_cooling": (
        "Artisan was disconnected for over 30 seconds during roasting, "
        "so a stop + cooling command was sent automatically for safety."
    ),
    "error.emergency_stop_activated": (
        "Emergency stop activated: preheat was cancelled and a stop + cool-down "
        "command was sent."
    ),
    "error.preheat_timeout": (
        "Preheat did not reach the target temperature ({target}C) within the "
        "time limit, so preheating was aborted."
    ),

    # M-notice-popup (2026-09-01): actual pop-up windows for safety-relevant
    # alerts (see ui/notice_popup.py) -- these are meant to be noticed even
    # when the user isn't looking at this window.
    "popup.ok_button": "OK",
    "popup.cooling_started_title": "Cooling Started",
    "popup.cooling_started_body": (
        "Cooling has started. If the fan doesn't sound louder within 10 "
        "seconds, first press \"Stop Cooling\" in this program, then slowly "
        "press Off -> Start -> Drop in Artisan, 3 seconds apart."
    ),
    "popup.connection_issue_title": "Connection Issue",
    "popup.connection_issue_body": "Connection was lost. Please check the Bluetooth status.",
    "popup.reconnecting_title": "Disconnected - Reconnecting",
    "popup.reconnected_title": "Reconnected",
    "popup.reconnected_body": "Reconnected.",
    "popup.ble_reconnect_failed_title": "Reconnect Failed",

    "guide.window_title": "Artisan Setup Guide",
    "guide.intro": (
        "Follow these steps in Artisan, in order, to connect it to this bridge. "
        "Click the [Copy] button next to any command box to copy that exact "
        "string to your clipboard, then paste it into the matching Artisan field."
    ),
    "guide.copy_button": "Copy",
    "guide.copied_button": "Copied!",

    "guide.step1_title": "Step 1 - Device (Config > Device)",
    "guide.step1_body": (
        "Set Meter to 'WebSocket', and check both ET (Environment Temp) and "
        "BT (Bean Temp) under Curves/LCDs."
    ),

    "guide.step2_title": "Step 2 - Port (Config > Port > WebSocket tab)",
    "guide.step2_body": (
        "Make sure you're on the 'WebSocket' tab, not 'Network'. Set Host to "
        "'localhost' and Port to the port shown on this bridge's screen "
        "(currently: {port}). Set Data Request to 'getData', Input1 Node to "
        "'BT', Input2 Node to 'ET', and Mode to 'C' (Celsius)."
    ),
    "guide.step2_data_request_label": "Data Request value",
    "guide.notice_websocket_nodes": (
        "⚠ Important: on Artisan's 'Config > Port > WebSocket' tab, Input1 "
        "Node MUST be set to 'BT', Input2 Node to 'ET', and Mode to 'C'. If "
        "these are left blank, no temperature will ever appear on screen."
    ),

    "guide.step3_title": "Step 3 - Sampling (Config > Sampling)",
    "guide.step3_body": (
        "Set the sampling interval to 2.0s, check 'Keep ON', and click OK. "
        "This dialog usually has no separate WebSocket Command field "
        "(confirmed on real hardware) -- if yours does, you can paste the "
        "command below into it, but it's fine if you don't see one. The "
        "bridge already polls temperature on its own without it, so you can "
        "just move on to step 4."
    ),
    "guide.step3_command_label": "Sampling command (HPTEMP)",

    "guide.step4_title": "Step 4 - Event Buttons (Config > Events > Config)",
    "guide.step4_body": (
        "Paste the matching command into each of these 5 buttons' WebSocket "
        "Command field. These are not raw roaster wire commands but safety "
        "tokens the bridge understands -- the bridge translates each one "
        "into the correct safe sequence (e.g. stop, then cool) before "
        "talking to the roaster."
    ),
    "guide.event_start_label": "START (begin preheat)",
    "guide.event_charge_label": "CHARGE (begin roasting)",
    "guide.event_drop_label": "DROP (stop the roast)",
    "guide.event_off_label": "OFF",
    "guide.event_cool_end_label": "COOL END (finish cooling)",

    "guide.step5_title": "Step 5 - Sliders (Config > Events > Sliders)",
    "guide.step5_body": (
        "Custom sliders require doubled curly braces ({{ }}) as escaping; the "
        "single braces ({}) inside the command are where Artisan substitutes "
        "the live slider value. Paste the strings below exactly as shown -- "
        "do not change the number of braces."
    ),
    "guide.slider_air_label": "Air (fan speed)",
    "guide.slider_drum_label": "Drum",
    "guide.slider_burner_label": "Burner (heat)",

    "guide.step6_title": "Step 6 - Temperature Unit (Config > Temperature)",
    "guide.step6_body": "Set this to Celsius Mode.",

    "guide.notice_message_history": (
        "⚠ Note: leave the 'Message History' start/end fields "
        "(startRoasting/endRoasting) blank. Filling them in doesn't break "
        "anything, but leaving them blank avoids confusion."
    ),

    "guide.followup_note": (
        "Note: a one-click Artisan settings preset (.aset) is not yet "
        "available (planned follow-up work). For now, please follow the "
        "steps above to configure Artisan manually."
    ),
}
