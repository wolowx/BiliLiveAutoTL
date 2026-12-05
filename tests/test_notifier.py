# -*- coding: utf-8 -*-
import src.notifier as notifier_mod
from src.notifier import Notifier


class FakeBackend:
    def __init__(self):
        self.calls = []

    def show(self, title, message, duration):
        self.calls.append((title, message, duration))


class FailingBackend:
    def show(self, title, message, duration):
        raise RuntimeError("backend boom")


def make_cfg(enabled=True, dedupe=300):
    return {
        "notify": {
            "enabled": enabled,
            "duration": "short",
            "dedupe_seconds": dedupe,
        }
    }


def test_sends_toast():
    backend = FakeBackend()
    n = Notifier(make_cfg(), backend=backend, clock=lambda: 0.0)
    n.notify("live_start", "开播", "主播开播了")
    assert backend.calls == [("开播", "主播开播了", "short")]


def test_dedupes_same_event_within_5_minutes():
    backend = FakeBackend()
    now = [0.0]
    n = Notifier(make_cfg(), backend=backend, clock=lambda: now[0])

    n.notify("live_start", "a", "x")
    now[0] = 299
    n.notify("live_start", "b", "x")
    assert len(backend.calls) == 1

    now[0] = 301
    n.notify("live_start", "c", "x")
    assert len(backend.calls) == 2


def test_allows_repeat_translation_event():
    backend = FakeBackend()
    n = Notifier(make_cfg(), backend=backend, clock=lambda: 0.0)
    n.notify("repeat_translation", "已拦截重复译文", "连续第 3 次：测试")
    assert backend.calls == [("已拦截重复译文", "连续第 3 次：测试", "short")]


def test_disabled_does_nothing():
    backend = FakeBackend()
    n = Notifier(make_cfg(enabled=False), backend=backend, clock=lambda: 0.0)
    n.notify("live_start", "a", "x")
    assert backend.calls == []


def test_backend_failure_falls_back_to_powershell(monkeypatch):
    calls = []

    class FakePowerShell:
        def show(self, title, message, duration):
            calls.append((title, message))

    monkeypatch.setattr(notifier_mod, "PowerShellBackend", FakePowerShell)
    n = Notifier(make_cfg(), backend=FailingBackend(), clock=lambda: 0.0)
    n.notify("live_start", "开播", "x")
    assert calls == [("开播", "x")]
