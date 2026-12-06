# -*- coding: utf-8 -*-
"""弹幕发送队列：断句、2~3 秒随机间隔、去重、过期丢弃、试运行。"""

from __future__ import annotations

import asyncio
import collections
import logging
import random
import time
from dataclasses import dataclass

from src.text_split import format_texts

log = logging.getLogger(__name__)


class SendAuthError(Exception):
    """登录失效 / 被禁言 / 权限不足：应立即停止。"""


class SendTransientError(Exception):
    """网络/限流/服务端错误：可重试或进入冷却。"""


@dataclass
class _Message:
    text: str
    created_at: float


class DanmakuSender:
    def __init__(
        self,
        cfg: dict,
        send_func,
        notifier,
        *,
        rng=None,
        clock=None,
        sleep=None,
    ):
        dcfg = (cfg or {}).get("danmaku", {})
        self.cfg = cfg or {}
        self.send_func = send_func
        self.notifier = notifier

        self.prefix = str(dcfg.get("prefix", "【"))
        self.suffix = str(dcfg.get("suffix", "】"))
        self.max_length = int(dcfg.get("max_length", 40))
        self.min_length = int(dcfg.get("min_length", 2))
        self.strip_period = bool(dcfg.get("strip_period", True))
        self.repeat_guard_enabled = bool(
            dcfg.get("repeat_guard_enabled", True)
        )
        self.repeat_guard_min_length = max(
            1, int(dcfg.get("repeat_guard_min_length", 6))
        )
        self.repeat_guard_max_consecutive = max(
            1, int(dcfg.get("repeat_guard_max_consecutive", 2))
        )

        self.dry_run = bool(self.cfg.get("dry_run", True))
        self.min_interval = float(dcfg.get("send_interval_min_seconds", 2.0))
        self.max_interval = float(dcfg.get("send_interval_max_seconds", 3.0))
        if self.max_interval < self.min_interval:
            self.max_interval = self.min_interval
        self.dedupe_seconds = float(dcfg.get("dedupe_seconds", 15))
        self.max_queue = max(1, int(dcfg.get("max_queue", 50)))
        self.max_age = float(dcfg.get("max_pipeline_age_seconds", 30))
        self.retry_count = max(0, int(dcfg.get("retry_count", 2)))
        self.failure_cooldown = float(
            dcfg.get("send_failure_cooldown_seconds", 300)
        )
        self.max_cooldowns = max(1, int(dcfg.get("send_failure_max_cooldowns", 3)))

        self.rng = rng or random.Random()
        self.clock = clock or time.monotonic
        self.sleep = sleep or asyncio.sleep

        self._queue: collections.deque[_Message] = collections.deque()
        self._event = asyncio.Event()
        self._idle = asyncio.Event()
        self._idle.set()
        self._stopped = False
        self._running = False
        self._last_send_at: float | None = None
        self._last_enqueue: dict[str, float] = {}
        self._last_part: str | None = None
        self._part_repeat_count = 0

        self.exit_code = 0
        self.sent_count = 0
        self.send_failure_count = 0
        self.cooldown_count = 0

    def apply_hot(self, values: dict) -> None:
        """热更新发送参数；下一条弹幕开始使用。"""
        if not isinstance(values, dict):
            return
        dry_run = values.get("dry_run")
        if isinstance(dry_run, bool):
            self.dry_run = dry_run
        for key, attr in (("prefix", "prefix"), ("suffix", "suffix")):
            value = values.get(key)
            if isinstance(value, str):
                setattr(self, attr, value)
        for key, attr, minimum in (
            ("max_length", "max_length", 1),
            ("min_length", "min_length", 1),
        ):
            value = values.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                setattr(self, attr, max(minimum, value))
        strip = values.get("strip_period")
        if isinstance(strip, bool):
            self.strip_period = strip
        enabled = values.get("repeat_guard_enabled")
        if isinstance(enabled, bool):
            self.repeat_guard_enabled = enabled
            if not enabled:
                self._last_part = None
                self._part_repeat_count = 0
        for key, attr in (
            ("repeat_guard_min_length", "repeat_guard_min_length"),
            ("repeat_guard_max_consecutive", "repeat_guard_max_consecutive"),
        ):
            value = values.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                setattr(self, attr, max(1, value))
        for key, attr in (
            ("send_interval_min_seconds", "min_interval"),
            ("send_interval_max_seconds", "max_interval"),
        ):
            value = values.get(key)
            if isinstance(value, (int, float)) and not isinstance(
                value, bool
            ):
                setattr(self, attr, max(0.1, float(value)))
        if self.max_interval < self.min_interval:
            self.max_interval = self.min_interval
        dedupe = values.get("dedupe_seconds")
        if isinstance(dedupe, (int, float)) and not isinstance(dedupe, bool):
            self.dedupe_seconds = max(0.0, float(dedupe))

    def _part_body(self, part: str) -> str:
        body = part
        if self.prefix and body.startswith(self.prefix):
            body = body[len(self.prefix) :]
        if self.suffix and body.endswith(self.suffix):
            body = body[: -len(self.suffix)]
        return body

    def _drop_repeated_parts(self, parts: list[str]) -> list[str]:
        """相同分段连续超过允许次数后丢弃，兜底模型复读被切段。"""
        if not self.repeat_guard_enabled:
            return parts
        kept: list[str] = []
        for part in parts:
            if part == self._last_part:
                self._part_repeat_count += 1
            else:
                self._last_part = part
                self._part_repeat_count = 1
            body = self._part_body(part)
            if (
                len(body) >= self.repeat_guard_min_length
                and self._part_repeat_count
                > self.repeat_guard_max_consecutive
            ):
                log.warning("拦截连续重复分段: %s", part)
                continue
            kept.append(part)
        return kept

    @property
    def consecutive_failures(self) -> int:
        return self.send_failure_count

    async def enqueue(self, text: str) -> None:
        if self._stopped:
            return
        parts = format_texts(
            text,
            prefix=self.prefix,
            suffix=self.suffix,
            max_length=self.max_length,
            min_length=self.min_length,
            strip_period=self.strip_period,
        )
        if not parts:
            return
        parts = self._drop_repeated_parts(parts)
        if not parts:
            return

        now = self.clock()
        key = "\n".join(parts)
        last = self._last_enqueue.get(key)
        if last is not None and now - last < self.dedupe_seconds:
            log.debug("dedupe enqueue: %s", key)
            return
        self._last_enqueue[key] = now
        cutoff = now - max(self.dedupe_seconds, 60.0)
        self._last_enqueue = {
            item: ts for item, ts in self._last_enqueue.items() if ts >= cutoff
        }

        for part in parts:
            self._queue.append(_Message(text=part, created_at=now))
        while len(self._queue) > self.max_queue:
            dropped = self._queue.popleft()
            log.warning("send queue full, dropped oldest: %s", dropped.text)

        self._idle.clear()
        self._event.set()

    async def wait_idle(self) -> None:
        await self._idle.wait()

    async def run(self) -> None:
        if self._running:
            return
        self._running = True
        try:
            while not self._stopped:
                self._event.clear()
                if not self._queue:
                    self._idle.set()
                    await self._event.wait()
                    continue

                msg = self._queue.popleft()
                if self.clock() - msg.created_at > self.max_age:
                    log.warning("dropped stale message: %s", msg.text)
                    if not self._queue:
                        self._idle.set()
                    continue

                await self._send_one(msg)
                if not self._queue:
                    self._idle.set()
        finally:
            self._running = False
            self._idle.set()

    async def stop(self) -> None:
        self._stopped = True
        self._event.set()
        self._idle.set()

    def reset(self) -> None:
        """下一场直播复用同一个发送器：清空上一场的停止状态和队列。"""
        self._stopped = False
        self._running = False
        self._queue.clear()
        self._event.clear()
        self._idle.set()
        self._last_send_at = None
        self._last_enqueue.clear()
        self._last_part = None
        self._part_repeat_count = 0
        self.exit_code = 0
        self.send_failure_count = 0
        self.cooldown_count = 0

    async def _send_one(self, msg: _Message) -> None:
        if self._last_send_at is not None:
            interval = self.rng.uniform(self.min_interval, self.max_interval)
            wait = self._last_send_at + interval - self.clock()
            if wait > 0:
                await self.sleep(wait)
        if self._stopped:
            return

        if self.dry_run:
            log.info("[dry-run] 将发送: %s", msg.text)
            self._last_send_at = self.clock()
            self.sent_count += 1
            return

        log.info("发送译文: %s", msg.text)
        try:
            await self._attempt_send(msg.text)
        except SendAuthError as exc:
            log.error("发送认证失败: %s", exc)
            self.exit_code = 3
            self._notify(
                "auth_error",
                "弹幕发送失败",
                "小号登录/权限失效，机器人已停止",
            )
            self._stopped = True
            self._event.set()
            return
        except SendTransientError as exc:
            log.warning("发送临时失败: %s", exc)
            self.send_failure_count += 1
            if self.send_failure_count >= 5:
                await self._enter_cooldown()
            return
        else:
            self.send_failure_count = 0
            self.sent_count += 1

        self._last_send_at = self.clock()

    async def _attempt_send(self, text: str) -> None:
        last_exc: SendTransientError | None = None
        for attempt in range(self.retry_count + 1):
            try:
                await self.send_func(text)
                return
            except SendAuthError:
                raise
            except SendTransientError as exc:
                last_exc = exc
                if attempt < self.retry_count:
                    backoff = 2.0 ** attempt
                    log.warning(
                        "发送重试 %d/%d，%.0f 秒后重试: %s",
                        attempt + 1,
                        self.retry_count,
                        backoff,
                        exc,
                    )
                    await self.sleep(backoff)
        raise last_exc or SendTransientError("发送失败")

    async def _enter_cooldown(self) -> None:
        self.cooldown_count += 1
        self.send_failure_count = 0
        if self.cooldown_count >= self.max_cooldowns:
            self.exit_code = 6
            self._notify(
                "send_stopped",
                "弹幕发送停止",
                "发送持续被限制，已停止",
            )
            log.error("发送连续被限制，停止（cooldown=%d）", self.cooldown_count)
            self._stopped = True
            self._event.set()
            return

        self._notify(
            "send_failure",
            "弹幕发送暂停",
            f"发送连续失败，暂停 {int(self.failure_cooldown)} 秒",
        )
        log.warning(
            "发送连续失败，进入冷却 %.0f 秒（第 %d/%d 次）",
            self.failure_cooldown,
            self.cooldown_count,
            self.max_cooldowns,
        )
        await self.sleep(self.failure_cooldown)
        self.send_failure_count = 0

    def _notify(self, event: str, title: str, message: str) -> None:
        if not self.notifier:
            return
        try:
            self.notifier.notify(event, title, message)
        except Exception as exc:
            log.warning("通知失败: %s", exc)
