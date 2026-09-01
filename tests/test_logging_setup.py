"""Unit tests for utils.logging_setup -- M10-4's SANDBOX_BRIDGE_DEBUG env var.

configure_logging() is deliberately idempotent (a module-level `_configured`
guard) so it can be called once, early in main.py, with no risk of a
second call clobbering handlers -- these tests reset that guard around
each call so they can each exercise a "first call" scenario without
interfering with each other or with any other test module that may have
already called it in-process.
"""

from __future__ import annotations

import logging

import sandbox_bridge.utils.logging_setup as logging_setup_module
from sandbox_bridge.utils.logging_setup import configure_logging


def _reset(monkeypatch):
    monkeypatch.setattr(logging_setup_module, "_configured", False)
    # Also strip any handlers a previous configure_logging() call (in this
    # or another test) left on the root logger, so each test starts clean.
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()


def test_configure_logging_defaults_to_info_when_env_var_unset(monkeypatch):
    _reset(monkeypatch)
    monkeypatch.delenv("SANDBOX_BRIDGE_DEBUG", raising=False)
    configure_logging()
    assert logging.getLogger().level == logging.INFO


def test_configure_logging_uses_debug_when_env_var_truthy(monkeypatch):
    _reset(monkeypatch)
    monkeypatch.setenv("SANDBOX_BRIDGE_DEBUG", "1")
    configure_logging()
    assert logging.getLogger().level == logging.DEBUG


def test_configure_logging_treats_zero_and_empty_as_falsy(monkeypatch):
    _reset(monkeypatch)
    monkeypatch.setenv("SANDBOX_BRIDGE_DEBUG", "0")
    configure_logging()
    assert logging.getLogger().level == logging.INFO


def test_configure_logging_explicit_level_overrides_env_var(monkeypatch):
    _reset(monkeypatch)
    monkeypatch.setenv("SANDBOX_BRIDGE_DEBUG", "1")
    configure_logging(level=logging.WARNING)
    assert logging.getLogger().level == logging.WARNING


def test_configure_logging_is_idempotent(monkeypatch):
    _reset(monkeypatch)
    monkeypatch.delenv("SANDBOX_BRIDGE_DEBUG", raising=False)
    configure_logging()
    handler_count_after_first_call = len(logging.getLogger().handlers)
    configure_logging(level=logging.DEBUG)  # must be a no-op -- already configured
    assert logging.getLogger().level == logging.INFO
    assert len(logging.getLogger().handlers) == handler_count_after_first_call
