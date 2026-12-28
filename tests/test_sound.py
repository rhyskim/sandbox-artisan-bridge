"""Unit tests for utils.sound -- the best-effort notification beep helper.

M10-1 (plan.md 3-2): notify() must never raise, on any platform or in any
environment (no audio device, muted OS, sandboxed CI), since it's called
from the background asyncio thread whenever a preheat reaches its target
temperature -- a broken speaker must never take down the bridge or a
roast in progress.
"""

from __future__ import annotations

import builtins

import sandbox_bridge.utils.sound as sound_module
from sandbox_bridge.utils.sound import notify, notify_system_beep


def test_notify_returns_true_when_winsound_succeeds(monkeypatch):
    calls = []

    class _FakeWinsound:
        def MessageBeep(self):
            calls.append("beeped")

    original_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "winsound":
            return _FakeWinsound()
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    assert notify() is True
    assert calls == ["beeped"]


def test_notify_returns_false_when_winsound_is_unavailable(monkeypatch):
    original_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "winsound":
            raise ImportError("no winsound on this platform")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    assert notify() is False  # must not raise -- non-Windows/no winsound


def test_notify_absorbs_exceptions_from_message_beep(monkeypatch):
    class _BrokenWinsound:
        def MessageBeep(self):
            raise RuntimeError("no audio device")

    original_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "winsound":
            return _BrokenWinsound()
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    assert notify() is False  # must not raise even though MessageBeep blew up


def _install_fake_winsound(monkeypatch, fake):
    original_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "winsound":
            return fake
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)


class _FakeWinsoundConstants:
    """winsound module-level constants notify() references directly
    (winsound.SND_FILENAME / winsound.SND_ASYNC) -- a fake object must
    define these too, since the real module is never imported in these
    tests."""

    SND_FILENAME = 0x20000
    SND_ASYNC = 0x1


def test_notify_plays_bundled_wav_via_playsound_when_asset_exists(monkeypatch, tmp_path):
    """M-notice-popup (2026-09-01): the primary sound path -- PlaySound
    the bundled WAV, not the generic MessageBeep, when the asset is
    present."""
    sound_dir = tmp_path / "assets" / "sounds"
    sound_dir.mkdir(parents=True)
    wav_path = sound_dir / "notification.wav"
    wav_path.write_bytes(b"RIFF....WAVEfmt ")  # content is irrelevant, only existence matters here

    calls = []

    class _FakeWinsound(_FakeWinsoundConstants):
        def PlaySound(self, path, flags):
            calls.append(("PlaySound", path, flags))

        def MessageBeep(self):
            calls.append(("MessageBeep",))

    _install_fake_winsound(monkeypatch, _FakeWinsound())
    monkeypatch.setattr(sound_module, "bundled_root", lambda: tmp_path)

    assert notify() is True
    assert len(calls) == 1
    assert calls[0][0] == "PlaySound"
    assert calls[0][1] == str(wav_path)
    assert calls[0][2] == (_FakeWinsoundConstants.SND_FILENAME | _FakeWinsoundConstants.SND_ASYNC)


def test_notify_falls_back_to_message_beep_when_playsound_fails(monkeypatch, tmp_path):
    sound_dir = tmp_path / "assets" / "sounds"
    sound_dir.mkdir(parents=True)
    (sound_dir / "notification.wav").write_bytes(b"not really a wav")

    calls = []

    class _FakeWinsound(_FakeWinsoundConstants):
        def PlaySound(self, path, flags):
            raise RuntimeError("codec not supported")

        def MessageBeep(self):
            calls.append("beeped")

    _install_fake_winsound(monkeypatch, _FakeWinsound())
    monkeypatch.setattr(sound_module, "bundled_root", lambda: tmp_path)

    assert notify() is True  # degrades to the beep, never raises
    assert calls == ["beeped"]


def test_notify_falls_back_to_message_beep_when_asset_missing(monkeypatch, tmp_path):
    """An empty tmp_path has no assets/sounds/notification.wav -- notify()
    must skip straight to MessageBeep rather than calling PlaySound with a
    nonexistent path."""
    calls = []

    class _FakeWinsound(_FakeWinsoundConstants):
        def PlaySound(self, path, flags):
            calls.append("PlaySound called (should not happen)")

        def MessageBeep(self):
            calls.append("beeped")

    _install_fake_winsound(monkeypatch, _FakeWinsound())
    monkeypatch.setattr(sound_module, "bundled_root", lambda: tmp_path)

    assert notify() is True
    assert calls == ["beeped"]


def test_notify_system_beep_uses_message_beep_never_the_bundled_wav(monkeypatch, tmp_path):
    """Real-hardware feedback (2026-09-01): the "BLE disconnected,
    retrying" popup must sound like a plain OS ding, not the custom
    ringtone -- notify_system_beep() must never even look at the bundled
    WAV asset, unlike notify()."""
    sound_dir = tmp_path / "assets" / "sounds"
    sound_dir.mkdir(parents=True)
    (sound_dir / "notification.wav").write_bytes(b"RIFF....WAVEfmt ")

    calls = []

    class _FakeWinsound(_FakeWinsoundConstants):
        def PlaySound(self, path, flags):
            calls.append("PlaySound called (should not happen)")

        def MessageBeep(self):
            calls.append("beeped")

    _install_fake_winsound(monkeypatch, _FakeWinsound())
    monkeypatch.setattr(sound_module, "bundled_root", lambda: tmp_path)

    assert notify_system_beep() is True
    assert calls == ["beeped"]


def test_notify_system_beep_returns_false_when_winsound_is_unavailable(monkeypatch):
    original_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "winsound":
            raise ImportError("no winsound on this platform")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    assert notify_system_beep() is False


def test_notify_system_beep_absorbs_exceptions(monkeypatch):
    class _BrokenWinsound:
        def MessageBeep(self):
            raise RuntimeError("no audio device")

    _install_fake_winsound(monkeypatch, _BrokenWinsound())

    assert notify_system_beep() is False  # must not raise


def test_notify_is_trivially_monkeypatchable_as_a_whole():
    # Confirms the function itself is a simple, replaceable callable --
    # the way ui/main_window.py (a later milestone) is expected to
    # monkeypatch it in its own tests.
    calls = []
    original = sound_module.notify
    try:
        sound_module.notify = lambda: calls.append("called") or True
        assert sound_module.notify() is True
        assert calls == ["called"]
    finally:
        sound_module.notify = original


# --- notify_pre_alert(): the preheat pre-alert sound -------------------------


def test_pre_alert_sound_is_the_notification_wav_for_now():
    assert sound_module.PRE_ALERT_SOUND == "notification.wav"


def test_notify_pre_alert_plays_the_pre_alert_sound_file(monkeypatch, tmp_path):
    sound_dir = tmp_path / "assets" / "sounds"
    sound_dir.mkdir(parents=True)
    (sound_dir / "notification.wav").write_bytes(b"RIFF....WAVEfmt ")
    (sound_dir / "pre_alert_test.wav").write_bytes(b"RIFF....WAVEfmt ")

    calls = []

    class _FakeWinsound(_FakeWinsoundConstants):
        def PlaySound(self, path, flags):
            calls.append(path)

        def MessageBeep(self):
            calls.append("beeped")

    _install_fake_winsound(monkeypatch, _FakeWinsound())
    monkeypatch.setattr(sound_module, "bundled_root", lambda: tmp_path)

    assert sound_module.notify_pre_alert() is True
    assert calls == [str(sound_dir / "notification.wav")]

    # Swapping the constant is all it takes to give the pre-alert its own file.
    calls.clear()
    monkeypatch.setattr(sound_module, "PRE_ALERT_SOUND", "pre_alert_test.wav")
    assert sound_module.notify_pre_alert() is True
    assert calls == [str(sound_dir / "pre_alert_test.wav")]


def test_notify_pre_alert_falls_back_to_message_beep_when_asset_missing(monkeypatch, tmp_path):
    calls = []

    class _FakeWinsound(_FakeWinsoundConstants):
        def PlaySound(self, path, flags):
            calls.append("PlaySound called (should not happen)")

        def MessageBeep(self):
            calls.append("beeped")

    _install_fake_winsound(monkeypatch, _FakeWinsound())
    monkeypatch.setattr(sound_module, "bundled_root", lambda: tmp_path)

    assert sound_module.notify_pre_alert() is True
    assert calls == ["beeped"]


def test_notify_pre_alert_returns_false_when_winsound_is_unavailable(monkeypatch):
    original_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "winsound":
            raise ImportError("no winsound on this platform")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)

    assert sound_module.notify_pre_alert() is False


def test_notify_pre_alert_absorbs_exceptions(monkeypatch, tmp_path):
    sound_dir = tmp_path / "assets" / "sounds"
    sound_dir.mkdir(parents=True)
    (sound_dir / "notification.wav").write_bytes(b"not really a wav")

    class _BrokenWinsound(_FakeWinsoundConstants):
        def PlaySound(self, path, flags):
            raise RuntimeError("codec not supported")

        def MessageBeep(self):
            raise RuntimeError("no audio device")

    _install_fake_winsound(monkeypatch, _BrokenWinsound())
    monkeypatch.setattr(sound_module, "bundled_root", lambda: tmp_path)

    assert sound_module.notify_pre_alert() is False  # must not raise
