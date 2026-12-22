# -*- coding: utf-8 -*-
"""开播/下播状态机与轮询。"""

from __future__ import annotations

import asyncio
import logging
import time

log = logging.getLogger(__name__)


class RoomMonitorError(Exception):
    pass


class RoomStateMachine:
    def __init__(self, offline_exit_seconds: float):
        self.offline_exit_seconds = float(offline_exit_seconds)
        self._seen_live = False
        self._offline_since: float | None = None

    def update(self, is_live: bool, now: float) -> str:
        if is_live:
            self._seen_live = True
            self._offline_since = None
            return "live"
        if not self._seen_live:
            return "waiting"
        if self._offline_since is None:
            self._offline_since = float(now)
            return "offline"
        if float(now) - self._offline_since >= self.offline_exit_seconds:
            return "exit"
        return "offline"


class RoomMonitor:
    def __init__(
        self,
        cfg: dict,
        get_room_info,
        notifier,
        sleep=asyncio.sleep,
        clock=None,
    ):
        self.cfg = cfg or {}
        self.get_room_info = get_room_info
        self.notifier = notifier
        self.sleep = sleep
        self.clock = clock or time.monotonic

        self.poll_interval = max(
            1.0, float(self.cfg.get("poll_interval_seconds", 30))
        )
        self.max_wait = float(self.cfg.get("max_wait_for_live_seconds", 7200))
        self.offline_exit = float(self.cfg.get("offline_exit_seconds", 600))
        self.api_error_timeout = 1800.0

        self._api_error_count = 0
        self._api_error_since: float | None = None
        self.last_live: bool | None = None

    def apply_hot(self, values: dict) -> None:
        """热更新轮询间隔和最长等待；下一轮检查开始使用。"""
        if not isinstance(values, dict):
            return
        poll = values.get("poll_interval_seconds")
        if isinstance(poll, (int, float)) and not isinstance(poll, bool):
            self.poll_interval = max(1.0, float(poll))
        wait = values.get("max_wait_for_live_seconds")
        if isinstance(wait, (int, float)) and not isinstance(wait, bool):
            self.max_wait = max(60.0, float(wait))

    @staticmethod
    def _extract_live(info: dict) -> bool:
        if not isinstance(info, dict):
            return False
        status = info.get("live_status")
        if status is None and isinstance(info.get("room_info"), dict):
            status = info["room_info"].get("live_status")
        return status == 1

    async def _poll(self) -> bool | None:
        now = self.clock()
        try:
            info = await asyncio.wait_for(
                self.get_room_info(), timeout=20.0
            )
        except Exception as exc:
            self._api_error_count += 1
            if self._api_error_since is None:
                self._api_error_since = now
                log.warning("获取直播状态失败: %s", exc)
            if self._api_error_count == 5:
                self._notify(
                    "pipeline_error",
                    "直播状态获取失败",
                    "连续 5 次失败，继续重试",
                )
            if now - self._api_error_since >= self.api_error_timeout:
                self._notify(
                    "pipeline_error",
                    "直播状态获取失败",
                    "30 分钟仍失败，退出",
                )
                raise RoomMonitorError("获取直播状态连续失败 30 分钟")
            return None

        self._api_error_count = 0
        self._api_error_since = None
        live = self._extract_live(info)
        self.last_live = live
        return live

    async def refresh(self) -> bool | None:
        """主动查一次直播状态（供管线判断是否只是下播）。"""
        live = await self._poll()
        if live is not None:
            self.last_live = live
        return live

    async def wait_until_not_live(
        self, timeout_seconds: float | None = None
    ) -> bool:
        """等直播间变成未开播；用于音频重连失败后避免马上重启同一场。"""
        start = self.clock()
        while True:
            live = await self._poll()
            if live is False:
                return True
            if (
                timeout_seconds is not None
                and self.clock() - start >= timeout_seconds
            ):
                return False
            await self.sleep(self.poll_interval)

    async def wait_for_live(self) -> bool:
        start = self.clock()
        room = self.cfg.get("room_id") or "未知"
        logged_waiting = False
        while True:
            live = await self._poll()
            if live is True:
                log.info("直播间 %s 正在直播，开始拉流和翻译", room)
                return True
            if live is False and not logged_waiting:
                log.info(
                    "等待开播：直播间 %s（每 %.0f 秒检查一次，最长等待 %.0f 分钟）",
                    room,
                    self.poll_interval,
                    self.max_wait / 60.0,
                )
                logged_waiting = True
            if self.clock() - start >= self.max_wait:
                log.info("等待开播超时（直播间 %s）", room)
                return False
            await self.sleep(self.poll_interval)

    async def wait_until_offline(self) -> None:
        state = RoomStateMachine(self.offline_exit)
        state.update(True, self.clock())
        while True:
            live = await self._poll()
            if live is None:
                await self.sleep(self.poll_interval)
                continue
            if state.update(live, self.clock()) == "exit":
                return
            await self.sleep(self.poll_interval)

    def _notify(self, event: str, title: str, message: str) -> None:
        if not self.notifier:
            return
        try:
            self.notifier.notify(event, title, message)
        except Exception as exc:
            log.warning("通知失败: %s", exc)
