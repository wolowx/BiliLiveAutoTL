# -*- coding: utf-8 -*-
import src.sleep_guard as sleep_guard_module
from src.sleep_guard import ES_CONTINUOUS, ES_SYSTEM_REQUIRED, SleepGuard


def patch(monkeypatch):
    calls = []

    def fake(flags):
        calls.append(flags)
        return 1

    monkeypatch.setattr(sleep_guard_module, "_set_execution_state", fake)
    return calls


def test_sleep_guard_calls_set_thread_execution_state(monkeypatch):
    calls = patch(monkeypatch)
    guard = SleepGuard()
    guard.start()
    assert calls[-1] == ES_CONTINUOUS | ES_SYSTEM_REQUIRED


def test_sleep_guard_restores_on_stop(monkeypatch):
    calls = patch(monkeypatch)
    guard = SleepGuard()
    guard.start()
    guard.stop()
    assert calls[-1] == ES_CONTINUOUS
