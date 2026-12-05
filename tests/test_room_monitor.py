# -*- coding: utf-8 -*-
import asyncio

import pytest

from src.room_monitor import RoomMonitor, RoomStateMachine


def test_offline_to_live():
    sm = RoomStateMachine(600)
    assert sm.update(False, 0) == "waiting"
    assert sm.update(True, 10) == "live"


def test_brief_offline_does_not_exit():
    sm = RoomStateMachine(600)
    assert sm.update(True, 0) == "live"
    assert sm.update(False, 10) == "offline"
    assert sm.update(True, 300) == "live"
    assert sm.update(False, 400) == "offline"
    assert sm.update(False, 999) == "offline"
    assert sm.update(False, 1000) == "exit"


def test_offline_after_grace_exits():
    sm = RoomStateMachine(600)
    assert sm.update(True, 0) == "live"
    assert sm.update(False, 10) == "offline"
    assert sm.update(False, 611) == "exit"


class FakeTime:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    async def sleep(self, seconds):
        self.t += seconds
        await asyncio.sleep(0)


class FakeNotifier:
    def __init__(self):
        self.calls = []

    def notify(self, *args, **kwargs):
        self.calls.append((args, kwargs))


def make_cfg(max_wait=100, poll=10, offline_exit=250):
    return {
        "poll_interval_seconds": poll,
        "max_wait_for_live_seconds": max_wait,
        "offline_exit_seconds": offline_exit,
    }


async def test_max_wait_for_live_exits():
    clock = FakeTime()

    async def room_info():
        return {"live_status": 0}

    monitor = RoomMonitor(make_cfg(), room_info, FakeNotifier(), sleep=clock.sleep, clock=clock)
    assert await monitor.wait_for_live() is False
    assert clock.t >= 100


async def test_room_api_errors_are_retried():
    clock = FakeTime()
    calls = {"n": 0}
    notifier = FakeNotifier()

    async def room_info():
        calls["n"] += 1
        if calls["n"] <= 5:
            raise RuntimeError("api down")
        return {"live_status": 1}

    monitor = RoomMonitor(
        make_cfg(max_wait=1000),
        room_info,
        notifier,
        sleep=clock.sleep,
        clock=clock,
    )
    assert await monitor.wait_for_live() is True
    assert calls["n"] >= 6
    assert any(call[0][0] == "pipeline_error" for call in notifier.calls)


async def test_wait_until_not_live_returns_when_offline():
    clock = FakeTime()
    states = iter(
        [{"live_status": 1}, {"live_status": 1}, {"live_status": 0}]
    )

    async def room_info():
        return next(states)

    monitor = RoomMonitor(
        make_cfg(), room_info, FakeNotifier(), sleep=clock.sleep, clock=clock
    )
    assert await monitor.wait_until_not_live(timeout_seconds=100) is True


async def test_wait_until_not_live_times_out():
    clock = FakeTime()

    async def room_info():
        return {"live_status": 1}

    monitor = RoomMonitor(
        make_cfg(), room_info, FakeNotifier(), sleep=clock.sleep, clock=clock
    )
    assert await monitor.wait_until_not_live(timeout_seconds=30) is False
    assert clock.t >= 30


async def test_wait_until_offline_exits_after_grace():
    clock = FakeTime()
    states = iter(
        [
            {"live_status": 1},
            {"live_status": 1},
            {"live_status": 0},
            {"live_status": 0},
            {"live_status": 0},
        ]
    )
    notifier = FakeNotifier()

    async def room_info():
        try:
            return next(states)
        except StopIteration:
            return {"live_status": 0}

    monitor = RoomMonitor(
        make_cfg(offline_exit=25),
        room_info,
        notifier,
        sleep=clock.sleep,
        clock=clock,
    )
    await monitor.wait_until_offline()
    assert clock.t >= 45


def test_apply_hot_updates_poll_and_wait():
    monitor = RoomMonitor(
        {},
        lambda: None,
        FakeNotifier(),
    )
    monitor.apply_hot(
        {"poll_interval_seconds": 10, "max_wait_for_live_seconds": 120}
    )
    assert monitor.poll_interval == 10
    assert monitor.max_wait == 120
