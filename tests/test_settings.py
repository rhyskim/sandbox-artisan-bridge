"""Unit tests for config.settings -- focused on the preheat pre-alert fields.

Every test that touches disk goes through settings_file(), which lives under
Path.home(); run the suite with a temporary USERPROFILE/HOME so the real
~/.sandbox_bridge/settings.json is never read or written.
"""

import json

import pytest

import sandbox_bridge.config.settings as settings_module
from sandbox_bridge.config.settings import (
    DEFAULT_PREHEAT_PRE_ALERT_C,
    DEFAULT_PREHEAT_PRE_ALERT_ENABLED,
    PREHEAT_PRE_ALERT_MAX_C,
    PREHEAT_PRE_ALERT_MIN_C,
    Settings,
    load_settings,
    save_settings,
)


@pytest.fixture
def settings_path(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    monkeypatch.setattr(settings_module, "settings_file", lambda: path)
    return path


def test_pre_alert_defaults():
    settings = Settings()
    assert DEFAULT_PREHEAT_PRE_ALERT_ENABLED is True
    assert DEFAULT_PREHEAT_PRE_ALERT_C == 10
    assert settings.preheat_pre_alert_enabled is True
    assert settings.preheat_pre_alert_c == 10
    assert (PREHEAT_PRE_ALERT_MIN_C, PREHEAT_PRE_ALERT_MAX_C) == (1, 50)


def test_pre_alert_round_trips_through_disk(settings_path):
    save_settings(Settings(preheat_pre_alert_enabled=False, preheat_pre_alert_c=25))
    loaded = load_settings()
    assert loaded.preheat_pre_alert_enabled is False
    assert loaded.preheat_pre_alert_c == 25


def test_old_settings_file_without_pre_alert_keys_still_loads(settings_path):
    # A settings.json written before this feature existed.
    settings_path.write_text(
        json.dumps(
            {
                "language": "en",
                "theme": "light",
                "ws_port": 8299,
                "autoconnect_enabled": False,
                "preheat_target_c": 200,
                "cooling_auto_stop_c": 45,
                "last_device": {"address": "AA:BB:CC:DD:EE:FF", "name": "R1"},
            }
        ),
        encoding="utf-8",
    )
    loaded = load_settings()
    assert loaded.preheat_target_c == 200
    assert loaded.cooling_auto_stop_c == 45
    assert loaded.ws_port == 8299
    assert loaded.preheat_pre_alert_enabled is True
    assert loaded.preheat_pre_alert_c == 10


@pytest.mark.parametrize("bad", ["yes", 1, 0, None, [], {}])
def test_pre_alert_enabled_wrong_type_falls_back_to_default(bad):
    assert Settings.from_dict({"preheat_pre_alert_enabled": bad}).preheat_pre_alert_enabled is True


@pytest.mark.parametrize("bad", ["10", 10.5, True, False, None, [], 0, 51, -5])
def test_pre_alert_c_wrong_type_or_out_of_range_falls_back_to_default(bad):
    assert Settings.from_dict({"preheat_pre_alert_c": bad}).preheat_pre_alert_c == 10


@pytest.mark.parametrize("good", [1, 20, 50])
def test_pre_alert_c_accepts_in_range_ints(good):
    assert Settings.from_dict({"preheat_pre_alert_c": good}).preheat_pre_alert_c == good


def test_bad_pre_alert_values_on_disk_do_not_break_loading(settings_path):
    settings_path.write_text(
        json.dumps({"preheat_target_c": 210, "preheat_pre_alert_enabled": "off", "preheat_pre_alert_c": "x"}),
        encoding="utf-8",
    )
    loaded = load_settings()
    assert loaded.preheat_target_c == 210
    assert loaded.preheat_pre_alert_enabled is True
    assert loaded.preheat_pre_alert_c == 10
