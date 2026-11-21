# -*- coding: utf-8 -*-
"""组件看门狗：心跳检查 + 自动重启。"""

from __future__ import annotations

import asyncio
import inspect
import logging
from dataclasses import dataclass

log = logging.getLogger(__name__)


@dataclass
class _Component:
    name: str
    is_alive: object
    restart: object
    failures: int = 0


async def _call(fn):
    result = fn()
    if inspect.isawaitable(result):
        return await result
    return result


class Watchdog:
    def __init__(self, notifier, interval: float = 5.0, sleep=asyncio.sleep):
        self.notifier = notifier
        self.interval = float(interval)
        self.sleep = sleep
        self._components: dict[str, _Component] = {}
        self._stopped = False
        self.fatal = asyncio.Event()

    def register(self, name: str, is_alive, restart) -> None:
        self._components[name] = _Component(name, is_alive, restart)

    async def run(self) -> None:
        while not self._stopped:
            for component in list(self._components.values()):
                if self._stopped:
                    break
                try:
                    alive = bool(await _call(component.is_alive))
                except Exception as exc:
                    log.warning("看门狗检查 %s 失败: %s", component.name, exc)
                    alive = False

                if alive:
                    component.failures = 0
                    continue

                try:
                    await _call(component.restart)
                except Exception as exc:
                    component.failures += 1
                    log.error(
                        "看门狗重启 %s 失败（%d/3）: %s",
                        component.name,
                        component.failures,
                        exc,
                    )
                    if component.failures >= 3:
                        self._notify(
                            "pipeline_error",
                            "组件重启失败",
                            f"{component.name} 连续 3 次重启失败，看门狗停止",
                        )
                        self._stopped = True
                        self.fatal.set()
                        return
                else:
                    component.failures = 0
                    log.warning("看门狗已重启 %s", component.name)

            if not self._stopped:
                await self.sleep(self.interval)

    async def stop(self) -> None:
        self._stopped = True

    def reset(self) -> None:
        """下一场直播重新启动看门狗，清掉上一场的停止/致命状态。"""
        self._stopped = False
        self.fatal.clear()
        for component in self._components.values():
            component.failures = 0

    def _notify(self, event: str, title: str, message: str) -> None:
        if not self.notifier:
            return
        try:
            self.notifier.notify(event, title, message)
        except Exception as exc:
            log.warning("通知失败: %s", exc)
