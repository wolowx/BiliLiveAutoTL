# -*- coding: utf-8 -*-
"""设置窗口到运行中机器人的热更新通道。

设置窗口把可热更新的字段写到 data/热更新.json；机器人每秒检查一次，
校验后直接修改运行中的对象，不需要重启。不能热更新的字段仍走保存/重启。
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path

from src.config import build_system_prompt

log = logging.getLogger("autotl.hot_reload")

HOT_FILE_NAME = "热更新.json"


def hot_path(base_dir: Path) -> Path:
    return Path(base_dir) / "data" / HOT_FILE_NAME


def read_hot(path: Path) -> dict | None:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_hot(
    path: Path,
    values: dict,
    *,
    scheme_id: str = "",
    room_id: int | None = None,
    seq: int | None = None,
) -> int:
    """原子写入热更新文件；seq 递增用于让机器人识别新版本。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    sequence = int(seq if seq is not None else time.time_ns())
    payload = {
        "version": 1,
        "seq": sequence,
        "scheme_id": str(scheme_id or ""),
        "values": values,
    }
    if room_id is not None:
        payload["room_id"] = int(room_id)
    temp = path.with_name(path.name + ".part")
    temp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temp.replace(path)
    return sequence


def _number(values: dict, key: str, default=None):
    value = values.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return value


class HotReloader:
    """持有运行中对象，按热更新文件修改它们。"""

    def __init__(
        self,
        path: Path,
        *,
        sender=None,
        translator=None,
        room_monitor=None,
        config: dict | None = None,
        poll_seconds: float = 1.0,
    ):
        config = config or {}
        self.path = Path(path)
        self.sender = sender
        self.translator = translator
        self.room_monitor = room_monitor
        self.config = config
        self.room_id = int(config.get("room_id") or 0)
        self.keep_waiting = bool(config.get("keep_waiting", False))
        self.max_wait_seconds = int(
            config.get("max_wait_for_live_seconds", 7200) or 7200
        )
        self.poll_seconds = max(0.2, float(poll_seconds))
        self.pipeline = None
        self._seq = None
        self._values: dict = {}
        self._scheme_id = ""
        self._room_id: int | None = None
        self._task: asyncio.Task | None = None

    # ------------------------------------------------------------ 生命周期
    def prime(self) -> bool:
        """记录启动时已有的文件版本，但不应用旧值。

        启动参数以 config.json / 用户设置.ini 为准；热更新文件只用于
        机器人运行期间收到的新改动。这样可以避免旧的试运行开关覆盖
        用户后来手动修改的配置。
        """
        data = read_hot(self.path)
        if data is None:
            return False
        self._seq = data.get("seq")
        return True

    def attach_pipeline(self, pipeline) -> None:
        """每场直播新建 Pipeline 后调用，把当前热更新值补上。"""
        self.pipeline = pipeline
        if self._values:
            self._apply_values(self._values)

    def poll(self) -> bool:
        data = read_hot(self.path)
        if data is None:
            return False
        if data.get("seq") == self._seq:
            return False
        self._remember(data)
        self._apply_values(self._values)
        return True

    async def run(self) -> None:
        while True:
            await asyncio.sleep(self.poll_seconds)
            try:
                self.poll()
            except Exception as exc:  # 热更新不能影响主流程
                log.warning("热更新检查失败: %s", exc, exc_info=True)

    def start(self) -> asyncio.Task:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self.run())
        return self._task

    async def stop(self) -> None:
        task = self._task
        self._task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass

    # ------------------------------------------------------------ 应用
    def _remember(self, data: dict) -> None:
        self._seq = data.get("seq")
        values = data.get("values")
        self._values = values if isinstance(values, dict) else {}
        self._scheme_id = str(data.get("scheme_id") or "")
        room = data.get("room_id")
        self._room_id = int(room) if isinstance(room, (int, float)) else None

    def _scheme_matches(self, translation: dict) -> bool:
        if self.translator is None:
            return False
        current = str(getattr(self.translator, "scheme_id", "") or "")
        incoming = self._scheme_id
        if current and incoming and current != incoming:
            return False
        model = translation.get("model")
        if isinstance(model, str) and model:
            if model != str(getattr(self.translator, "model", "")):
                return False
        api_base = translation.get("api_base")
        if isinstance(api_base, str) and api_base:
            if api_base != str(getattr(self.translator, "api_base", "")):
                return False
        return True

    def _apply_values(self, values: dict) -> None:
        applied: list[str] = []
        try:
            dry_run = values.get("dry_run")
            if isinstance(dry_run, bool) and self.sender is not None:
                self.sender.apply_hot({"dry_run": dry_run})
                applied.append("试运行")

            keep_waiting = values.get("keep_waiting")
            if isinstance(keep_waiting, bool):
                self.keep_waiting = keep_waiting
                applied.append("结束后继续等待")

            poll = _number(values, "poll_interval_seconds")
            if poll is not None and self.room_monitor is not None:
                self.room_monitor.apply_hot(
                    {"poll_interval_seconds": poll}
                )
                applied.append("轮询间隔")

            wait = _number(values, "max_wait_for_live_seconds")
            if wait is not None:
                self.max_wait_seconds = int(wait)
                if self.room_monitor is not None:
                    self.room_monitor.apply_hot(
                        {"max_wait_for_live_seconds": wait}
                    )
                applied.append("最长等待")

            danmaku = values.get("danmaku")
            if isinstance(danmaku, dict):
                if self.sender is not None:
                    self.sender.apply_hot(danmaku)
                if self.pipeline is not None:
                    self.pipeline.apply_hot_danmaku(danmaku)
                applied.append("弹幕")

            vad = values.get("vad")
            if isinstance(vad, dict) and self.pipeline is not None:
                self.pipeline.vad.apply_hot(vad)
                pipeline_config = getattr(self.pipeline, "config", None)
                if isinstance(pipeline_config, dict):
                    pipeline_config.setdefault("vad", {}).update(vad)
                applied.append("VAD")

            translation = values.get("translation")
            if isinstance(translation, dict) and self._scheme_matches(
                translation
            ):
                if self.translator is not None:
                    self.translator.apply_hot(translation)
                if self.pipeline is not None:
                    turns = _number(translation, "context_turns")
                    if turns is not None:
                        self.pipeline.context_turns = max(0, int(turns))
                applied.append("翻译参数")

                prompt = translation.get("prompt")
                glossary = translation.get("glossary")
                if isinstance(prompt, str) or isinstance(glossary, str):
                    if self.translator is not None:
                        room_matches = (
                            self._room_id is None
                            or int(self._room_id) == int(self.room_id)
                        )
                        self.translator.system_prompt = build_system_prompt(
                            prompt if isinstance(prompt, str) else "",
                            glossary
                            if isinstance(glossary, str) and room_matches
                            else "",
                        )
                        applied.append("提示词/术语表")
        except Exception as exc:
            log.warning("热更新应用失败: %s", exc, exc_info=True)
            return
        if applied:
            log.info("已应用热更新：%s", "、".join(applied))
