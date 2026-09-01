"""Verify the Korean and English string tables stay in sync.

A key present in one language but missing from the other would silently
render as "[[key]]" in the GUI for one language only -- this test catches
that at CI time instead of at demo time.
"""

from sandbox_bridge.i18n import en, ko
from sandbox_bridge.i18n.translator import Translator, bilingual


def test_ko_en_have_identical_keys():
    ko_keys = set(ko.STRINGS.keys())
    en_keys = set(en.STRINGS.keys())
    assert ko_keys == en_keys, (
        f"Key mismatch -- only in ko: {ko_keys - en_keys}, only in en: {en_keys - ko_keys}"
    )


def test_translator_defaults_to_korean():
    translator = Translator()
    assert translator.language == "ko"
    assert translator.tr("device.scan_button") == "기기 검색"


def test_translator_switches_language():
    translator = Translator(language="ko")
    translator.set_language("en")
    assert translator.tr("device.scan_button") == "Scan for Devices"


def test_translator_formats_placeholders():
    translator = Translator(language="en")
    assert translator.tr("status.server_running", port=8080) == "Running (port 8080)"


def test_translator_missing_key_does_not_raise():
    translator = Translator(language="ko")
    assert translator.tr("this.key.does.not.exist") == "[[this.key.does.not.exist]]"


# --- bilingual() -- for backend/log messages, independent of GUI language --

def test_bilingual_includes_both_languages():
    result = bilingual("error.bluetooth_unavailable")
    assert ko.STRINGS["error.bluetooth_unavailable"] in result
    assert en.STRINGS["error.bluetooth_unavailable"] in result
    assert " | " in result


def test_bilingual_formats_placeholders_in_both_languages():
    result = bilingual("error.ws_port_in_use", port=8080)
    assert "8080" in result
    ko_part, en_part = result.split(" | ")
    assert ko_part == ko.STRINGS["error.ws_port_in_use"].format(port=8080)
    assert en_part == en.STRINGS["error.ws_port_in_use"].format(port=8080)


def test_bilingual_missing_key_does_not_raise():
    result = bilingual("this.key.does.not.exist")
    assert result == "[[this.key.does.not.exist]] | [[this.key.does.not.exist]]"
