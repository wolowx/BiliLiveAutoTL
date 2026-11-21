# -*- coding: utf-8 -*-
import asyncio

from src.watchdog import Watchdog


class FakeNotifier:
    def __init__(self):
        self.calls = []

    def notify(self, *args, **kwargs):
        self.calls.append((args, kwargs))


async def fast_sleep(seconds):
    await asyncio.sleep(0)


async def test_watchdog_reset_allows_reuse_after_stop():
    watchdog = Watchdog(FakeNotifier(), interval=0, sleep=fast_sleep)
    watchdog.register("x", lambda: True, lambda: None)
    watchdog._components["x"].failures = 2
    await watchdog.stop()
    watchdog.fatal.set()

    watchdog.reset()

    assert watchdog._stopped is False
    assert watchdog.fatal.is_set() is False
    assert watchdog._components["x"].failures == 0


async def test_watchdog_restarts_dead_component():
    restarted = []
    watchdog = Watchdog(FakeNotifier(), interval=0, sleep=fast_sleep)

    async def restart():
        restarted.append(1)
        await watchdog.stop()

    watchdog.register("x", lambda: False, restart)
    await asyncio.wait_for(watchdog.run(), 1)
    assert restarted == [1]


async def test_watchdog_notifies_after_restart_failure():
    notifier = FakeNotifier()
    watchdog = Watchdog(notifier, interval=0, sleep=fast_sleep)

    async def restart():
        raise RuntimeError("boom")

    watchdog.register("x", lambda: False, restart)
    await asyncio.wait_for(watchdog.run(), 1)
    assert any(call[0][0] == "pipeline_error" for call in notifier.calls)
