"""Shared pytest fixtures for test isolation across modules.

Several authentication test modules reload core.config or toggle AUTH_ENABLED
at module/test scope. Resetting AUTH_ENABLED between tests prevents order-
dependent 401 failures in unrelated route tests.
"""

from __future__ import annotations

import os
import sys

import pytest


@pytest.fixture(autouse=True)
def _reset_auth_enabled_between_tests(monkeypatch):
    monkeypatch.delenv("AUTH_ENABLED", raising=False)
    cfg = sys.modules.get("core.config")
    if cfg is not None:
        monkeypatch.setattr(cfg, "AUTH_ENABLED", False, raising=False)
    yield
