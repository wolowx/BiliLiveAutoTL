# -*- coding: utf-8 -*-
import asyncio
import random

from src.danmaku_sender import DanmakuSender


class FakeClock:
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


def make_cfg(**overrides):
    cfg = {
        "dry_run": False,
        "danmaku": {
            "prefix": "【",
            "suffix": "】",
            "max_length": 40,
            "min_length": 2,
            "strip_period": True,
            "send_interval_min_seconds": 2.0,
            "send_interval_max_seconds": 3.0,
            "dedupe_seconds": 15,
            "max_queue": 50,
            "max_pipeline_age_seconds": 30,
            "retry_count": 2,
            "send_failure_cooldown_seconds": 300,
            "send_failure_max_cooldowns": 3,
        },
    }
    cfg.update(overrides)
    return cfg


class Recorder:
    def __init__(self, clock=None):
        self.sent = []
        self.times = []
        self.clock = clock

    async def __call__(self, text):
        self.sent.append(text)
        if self.clock is not None:
            self.times.append(self.clock.t)


async def run_sender(sender):
    task = asyncio.create_task(sender.run())
    await sender.wait_idle()
    await sender.stop()
    await asyncio.wait_for(task, 1)


async def test_enqueue_splits_long_text_in_order():
    clock = FakeClock()
    rec = Recorder(clock)
    sender = DanmakuSender(
        make_cfg(), rec, FakeNotifier(), clock=clock, sleep=clock.sleep, rng=random.Random(0)
    )
    await sender.enqueue("あ" * 50)
    await run_sender(sender)
    assert len(rec.sent) == 2
    assert all(item.startswith("【") and item.endswith("】") for item in rec.sent)


async def test_interval_is_between_2_and_3_seconds():
    clock = FakeClock()
    rec = Recorder(clock)
    sender = DanmakuSender(
        make_cfg(), rec, FakeNotifier(), clock=clock, sleep=clock.sleep, rng=random.Random(1)
    )
    await sender.enqueue("第一条")
    await sender.enqueue("第二条")
    await run_sender(sender)
    assert len(rec.times) == 2
    assert 2.0 <= rec.times[1] - rec.times[0] <= 3.0


async def test_dedupe_same_text_within_15_seconds():
    clock = FakeClock()
    rec = Recorder(clock)
    sender = DanmakuSender(
        make_cfg(), rec, FakeNotifier(), clock=clock, sleep=clock.sleep, rng=random.Random(0)
    )
    await sender.enqueue("重复的话")
    await sender.enqueue("重复的话")
    await run_sender(sender)
    assert len(rec.sent) == 1


async def test_queue_full_drops_oldest():
    clock = FakeClock()
    rec = Recorder(clock)
    sender = DanmakuSender(
        make_cfg(danmaku=dict(make_cfg()["danmaku"], max_queue=2)),
        rec,
        FakeNotifier(),
        clock=clock,
        sleep=clock.sleep,
        rng=random.Random(0),
    )
    await sender.enqueue("第一条")
    await sender.enqueue("第二条")
    await sender.enqueue("第三条")
    await run_sender(sender)
    assert len(rec.sent) == 2
    assert "第二条" in rec.sent[0]
    assert "第三条" in rec.sent[1]


async def test_dry_run_does_not_call_send_func():
    clock = FakeClock()
    rec = Recorder(clock)
    sender = DanmakuSender(
        make_cfg(dry_run=True),
        rec,
        FakeNotifier(),
        clock=clock,
        sleep=clock.sleep,
        rng=random.Random(0),
    )
    await sender.enqueue("试运行")
    await run_sender(sender)
    assert rec.sent == []


async def test_pipeline_age_drops_stale():
    clock = FakeClock()
    rec = Recorder(clock)
    sender = DanmakuSender(
        make_cfg(), rec, FakeNotifier(), clock=clock, sleep=clock.sleep, rng=random.Random(0)
    )
    await sender.enqueue("过期的话")
    clock.t = 31.0
    await run_sender(sender)
    assert rec.sent == []
