"""Persisted user settings.

Stored as JSON at utils.paths.settings_file(). This module owns the
on-disk schema and provides a small typed wrapper (Settings) so the rest
of the app never touches raw dicts.

Autoconnect (review-board feedback item 2): on a successful BLE
connection, app.py calls Settings.remember_device(...) to persist the
last-connected device's address/name. On the next launch, if
autoconnect_enabled is True and a last device is on record, app.py
attempts a silent background reconnect before showing the scan screen.
The GUI settings panel toggles autoconnect_enabled directly.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Optional

from sandbox_bridge.utils.logging_setup import get_logger
from sandbox_bridge.utils.paths import settings_file

logger = get_logger(__name__)

DEFAULT_WS_PORT = 8080
DEFAULT_LANGUAGE = "ko"
DEFAULT_THEME = "dark"
# M10-1 (plan.md 3-2): user-configurable preheat target temperature, in
# Celsius, used by core/bridge.py's outward "PREHEAT" (no args) rewrite.
# Safe range is 60-230C -- the settings panel (UI layer, next milestone)
# is responsible for clamping/rejecting out-of-range user input; this
# constant is just the shared default both settings.py and
# core/bridge.py's RoasterBridge.__init__ default to.
DEFAULT_PREHEAT_TARGET_C = 170
# M10-1 (plan.md 3-2): user-configurable cooling auto-stop threshold, in
# Celsius, used by core/bridge.py's 50C cooling auto-stop watchdog
# (RoasterBridge.cooling_auto_stop_c). Safe range is 30-80C (well under
# claude.md 8.4's 250C overheat guardrail) -- same "UI layer owns
# clamping/rejection" split as DEFAULT_PREHEAT_TARGET_C above.
DEFAULT_COOLING_AUTO_STOP_C = 50
# Preheat pre-alert: notify the user when ET reaches (preheat target - N)C,
# so they can get the beans ready. N is limited to 1-50C. from_dict falls
# back to these defaults for a missing, wrongly typed or out-of-range value.
DEFAULT_PREHEAT_PRE_ALERT_ENABLED = True
DEFAULT_PREHEAT_PRE_ALERT_C = 10
PREHEAT_PRE_ALERT_MIN_C = 1
PREHEAT_PRE_ALERT_MAX_C = 50


def _bool_or_default(value, default: bool) -> bool:
    return value if isinstance(value, bool) else default


def _int_in_range_or_default(value, default: int, min_value: int, max_value: int) -> int:
    # bool is a subclass of int -- reject it explicitly so `true` in the
    # JSON file can't turn into N=1.
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return value if min_value <= value <= max_value else default


@dataclass
class LastDevice:
    address: str
    name: str = ""


@dataclass
class Settings:
    language: str = DEFAULT_LANGUAGE
    theme: str = DEFAULT_THEME
    ws_port: int = DEFAULT_WS_PORT
    # Feedback item 2: autoconnect defaults to ON, user-togglable in the UI.
    autoconnect_enabled: bool = True
    # M10-1: user-configurable preheat target (60-230C, see
    # DEFAULT_PREHEAT_TARGET_C above for why the range lives here as a
    # comment rather than enforced code -- the UI owns real validation).
    preheat_target_c: int = DEFAULT_PREHEAT_TARGET_C
    # M10-1: user-configurable cooling auto-stop threshold (30-80C, see
    # DEFAULT_COOLING_AUTO_STOP_C above). Same "UI owns real validation"
    # split as preheat_target_c.
    cooling_auto_stop_c: int = DEFAULT_COOLING_AUTO_STOP_C
    # Preheat pre-alert on/off and N (see DEFAULT_PREHEAT_PRE_ALERT_C).
    preheat_pre_alert_enabled: bool = DEFAULT_PREHEAT_PRE_ALERT_ENABLED
    preheat_pre_alert_c: int = DEFAULT_PREHEAT_PRE_ALERT_C
    last_device: Optional[LastDevice] = field(default=None)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Settings":
        last_device_data = data.get("last_device")
        last_device = LastDevice(**last_device_data) if last_device_data else None
        return cls(
            language=data.get("language", DEFAULT_LANGUAGE),
            theme=data.get("theme", DEFAULT_THEME),
            ws_port=data.get("ws_port", DEFAULT_WS_PORT),
            autoconnect_enabled=data.get("autoconnect_enabled", True),
            # M10-1: this key MUST be listed explicitly here (from_dict
            # enumerates every key by hand rather than splatting `data`) --
            # forgetting it is exactly the "silently loads old settings
            # without the new field" trap plan.md calls out; a field added
            # to the dataclass above but not to this list would just keep
            # falling back to the default forever, with no error raised.
            preheat_target_c=data.get("preheat_target_c", DEFAULT_PREHEAT_TARGET_C),
            # M10-1: same "must be listed explicitly" trap as
            # preheat_target_c right above -- cooling_auto_stop_c would
            # otherwise silently keep falling back to the default forever
            # for any user who saved settings before this field existed.
            cooling_auto_stop_c=data.get("cooling_auto_stop_c", DEFAULT_COOLING_AUTO_STOP_C),
            # Same "must be listed explicitly" rule; these two are also
            # type/range-checked since a bad value would otherwise reach the
            # settings panel's entry and the bridge as-is.
            preheat_pre_alert_enabled=_bool_or_default(
                data.get("preheat_pre_alert_enabled"), DEFAULT_PREHEAT_PRE_ALERT_ENABLED
            ),
            preheat_pre_alert_c=_int_in_range_or_default(
                data.get("preheat_pre_alert_c"),
                DEFAULT_PREHEAT_PRE_ALERT_C,
                PREHEAT_PRE_ALERT_MIN_C,
                PREHEAT_PRE_ALERT_MAX_C,
            ),
            last_device=last_device,
        )

    def remember_device(self, address: str, name: str = "") -> None:
        self.last_device = LastDevice(address=address, name=name)


def load_settings() -> Settings:
    """Load settings from disk, falling back to defaults if missing/corrupt."""
    path = settings_file()
    if not path.exists():
        return Settings()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return Settings.from_dict(data)
    except (json.JSONDecodeError, OSError, TypeError) as exc:
        logger.warning("Failed to load settings from %s (%s); using defaults", path, exc)
        return Settings()


def save_settings(settings: Settings) -> None:
    """Persist settings to disk as JSON."""
    path = settings_file()
    path.write_text(json.dumps(settings.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
