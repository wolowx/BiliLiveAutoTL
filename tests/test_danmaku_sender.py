# -*- coding: utf-8 -*-
import asyncio
import logging
import random

from src.danmaku_sender import (
    DanmakuSender,
    SendAuthError,
    SendTransientError,
)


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


async def test_reset_allows_reuse_after_stop():
    sender = DanmakuSender(
        make_cfg(),
        Recorder(),
        FakeNotifier(),
        clock=FakeClock(),
        sleep=asyncio.sleep,
        rng=random.Random(0),
    )
    await sender.stop()
    sender.exit_code = 6
    sender.send_failure_count = 5
    sender.cooldown_count = 2

    sender.reset()

    assert sender._stopped is False
    assert sender.exit_code == 0
    assert sender.send_failure_count == 0
    assert sender.cooldown_count == 0
    assert not sender._queue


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


async def test_real_send_logs_translation_text(caplog):
    clock = FakeClock()
    rec = Recorder(clock)
    sender = DanmakuSender(
        make_cfg(),
        rec,
        FakeNotifier(),
        clock=clock,
        sleep=clock.sleep,
        rng=random.Random(0),
    )
    with caplog.at_level(logging.INFO, logger="src.danmaku_sender"):
        await sender.enqueue("测试译文")
        await run_sender(sender)
    assert any(
        "发送译文" in record.getMessage()
        and "测试译文" in record.getMessage()
        for record in caplog.records
    )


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


class AlwaysAuthFail:
    async def __call__(self, text):
        raise SendAuthError("auth")


class AlwaysTransientFail:
    async def __call__(self, text):
        raise SendTransientError("boom")


class Flaky:
    async def __call__(self, text):
        if "fail" in text:
            raise SendTransientError("boom")


async def test_auth_error_sets_exit_code_3_and_stops():
    clock = FakeClock()
    notifier = FakeNotifier()
    sender = DanmakuSender(
        make_cfg(),
        AlwaysAuthFail(),
        notifier,
        clock=clock,
        sleep=clock.sleep,
        rng=random.Random(0),
    )
    task = asyncio.create_task(sender.run())
    await sender.enqueue("测试")
    await asyncio.wait_for(task, 2)
    assert sender.exit_code == 3
    assert any(call[0][0] == "auth_error" for call in notifier.calls)


async def test_five_transient_failures_enter_300s_cooldown():
    clock = FakeClock()
    notifier = FakeNotifier()
    sender = DanmakuSender(
        make_cfg(),
        AlwaysTransientFail(),
        notifier,
        clock=clock,
        sleep=clock.sleep,
        rng=random.Random(0),
    )
    task = asyncio.create_task(sender.run())
    for i in range(5):
        await sender.enqueue(f"失败{i}")
    await sender.wait_idle()
    await sender.stop()
    await asyncio.wait_for(task, 2)
    assert sender.cooldown_count == 1
    assert sender.send_failure_count == 0
    assert sender.exit_code == 0
    assert any(
        call[0][0] == "send_failure" and "暂停" in call[0][2]
        for call in notifier.calls
    )


async def test_three_cooldowns_set_exit_code_6():
    clock = FakeClock()
    notifier = FakeNotifier()
    sender = DanmakuSender(
        make_cfg(),
        AlwaysTransientFail(),
        notifier,
        clock=clock,
        sleep=clock.sleep,
        rng=random.Random(0),
    )
    task = asyncio.create_task(sender.run())
    # 每次冷却后重新来 5 条新消息；冷却期间不补发旧消息（旧消息会过期被丢弃）
    for group in range(3):
        for i in range(5):
            await sender.enqueue(f"失败{group}-{i}")
        await sender.wait_idle()
    await asyncio.wait_for(task, 5)
    assert sender.cooldown_count == 3
    assert sender.exit_code == 6
    assert any(call[0][0] == "send_stopped" for call in notifier.calls)


async def test_success_resets_consecutive_failures():
    clock = FakeClock()
    sender = DanmakuSender(
        make_cfg(),
        Flaky(),
        FakeNotifier(),
        clock=clock,
        sleep=clock.sleep,
        rng=random.Random(0),
    )
    task = asyncio.create_task(sender.run())
    for i in range(4):
        await sender.enqueue(f"fail {i}")
    await sender.enqueue("ok")
    for i in range(4):
        await sender.enqueue(f"fail {i + 4}")
    await sender.wait_idle()
    await sender.stop()
    await asyncio.wait_for(task, 2)
    assert sender.cooldown_count == 0
    assert sender.send_failure_count == 4


def test_apply_hot_updates_send_settings():
    sender = DanmakuSender(make_cfg(), Recorder(), FakeNotifier())
    sender.apply_hot(
        {
            "dry_run": True,
            "prefix": "[",
            "suffix": "]",
            "max_length": 20,
            "min_length": 1,
            "strip_period": False,
            "send_interval_min_seconds": 1.5,
            "send_interval_max_seconds": 1.0,
        }
    )
    assert sender.dry_run is True
    assert sender.prefix == "["
    assert sender.suffix == "]"
    assert sender.max_length == 20
    assert sender.min_length == 1
    assert sender.strip_period is False
    assert sender.min_interval == 1.5
    assert sender.max_interval == 1.5


async def test_sender_drops_consecutive_duplicate_parts():
    clock = FakeClock()
    rec = Recorder(clock)
    sender = DanmakuSender(
        make_cfg(), rec, FakeNotifier(), clock=clock, sleep=clock.sleep, rng=random.Random(0)
    )

    # 120 字 -> 38 + 38 + 38 + 6，前三段完全相同
    await sender.enqueue("あ" * 120)
    await run_sender(sender)

    assert len(rec.sent) == 3
    assert rec.sent[0] == rec.sent[1]
    assert rec.sent[2] != rec.sent[1]


async def test_sender_allows_two_identical_parts():
    clock = FakeClock()
    rec = Recorder(clock)
    sender = DanmakuSender(
        make_cfg(), rec, FakeNotifier(), clock=clock, sleep=clock.sleep, rng=random.Random(0)
    )

    await sender.enqueue("あ" * 76)  # 38 + 38，恰好在允许的两次以内
    await run_sender(sender)

    assert len(rec.sent) == 2
    assert rec.sent[0] == rec.sent[1]


async def test_sender_hot_reload_repeat_guard_limit():
    clock = FakeClock()
    rec = Recorder(clock)
    sender = DanmakuSender(
        make_cfg(), rec, FakeNotifier(), clock=clock, sleep=clock.sleep, rng=random.Random(0)
    )
    sender.apply_hot({"repeat_guard_max_consecutive": 1})

    await sender.enqueue("あ" * 76)
    await run_sender(sender)

    assert len(rec.sent) == 1


async def test_sender_part_guard_can_be_disabled():
    cfg = make_cfg()
    cfg["danmaku"]["repeat_guard_enabled"] = False
    clock = FakeClock()
    rec = Recorder(clock)
    sender = DanmakuSender(
        cfg, rec, FakeNotifier(), clock=clock, sleep=clock.sleep, rng=random.Random(0)
    )

    await sender.enqueue("あ" * 120)
    await run_sender(sender)

    assert len(rec.sent) == 4
