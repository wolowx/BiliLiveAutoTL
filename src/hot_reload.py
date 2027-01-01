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
from src.running_state import update_running_state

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


_MISSING = object()
_TOP_LABELS = {
    "dry_run": "试运行",
    "keep_waiting": "结束后继续等待",
    "shutdown_after_live": "下播后关机",
    "poll_interval_seconds": "轮询间隔",
    "max_wait_for_live_seconds": "最长等待",
}
_DANMAKU_LABELS = {
    "send_interval_min_seconds": "发送间隔最小",
    "send_interval_max_seconds": "发送间隔最大",
    "prefix": "前缀",
    "suffix": "后缀",
    "max_length": "最大字数",
    "min_length": "最小字数",
    "strip_period": "删句号",
    "repeat_guard_enabled": "重复拦截启用",
    "repeat_guard_min_length": "重复拦截最少字数",
    "repeat_guard_max_consecutive": "重复拦截允许次数",
    "repeat_guard_reset_after": "重复拦截清空上下文",
}
_VAD_LABELS = {
    "mode": "VAD 模式",
    "energy_threshold": "能量阈值",
    "noise_margin_db": "自适应灵敏度",
    "absolute_floor_dbfs": "绝对静音门限",
    "max_speech_seconds": "最长一句",
    "silence_seconds": "句末停顿",
}
_TRANSLATION_LABELS = {
    "temperature": "温度",
    "context_turns": "上下文轮数",
    "thinking_style": "禁用思考",
    "streaming": "流式传输",
    "json_response": "结构化 JSON",
    "no_system_role": "无 system 角色",
    "prompt": "提示词",
    "glossary": "术语表",
}
_SKIP_LINE_LABELS = {
    "enabled": "启用台词过滤",
    "auto_detect": "自动跳过重复台词",
    "repeat_threshold": "重复台词阈值",
    "min_length": "跳过最短字数",
    "similarity_threshold": "跳过相似度阈值",
    "log_skipped": "记录跳过日志",
    "session_only": "按本次直播累计",
}
_VOICE_FILTER_LABELS = {
    "enable_vocal_separation": "启用人声分离",
    "feed_denoised_to_asr": "降噪音频送入识别",
    "enable_voiceprint": "启用声纹过滤",
    "similarity_threshold": "声纹相似度阈值",
    "short_threshold_relax": "声纹短句放宽",
}


def _format_value(value) -> str:
    if isinstance(value, bool):
        return "开" if value else "关"
    if isinstance(value, float):
        return f"{value:g}"
    if isinstance(value, str):
        return repr(value)
    return str(value)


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
        self.shutdown_after_live = bool(
            config.get("shutdown_after_live", False)
        )
        self.max_wait_seconds = int(
            config.get("max_wait_for_live_seconds", 7200) or 7200
        )
        self.poll_seconds = max(0.2, float(poll_seconds))
        self.pipeline = None
        self._seq = None
        self._values: dict = {}
        self._last_values: dict = {}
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
        values = data.get("values")
        self._last_values = values if isinstance(values, dict) else {}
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

    def _diff(
        self,
        section: str | None,
        labels: dict,
        data: dict,
        old: dict,
    ) -> list[str]:
        old_data = old.get(section) if section else old
        if not isinstance(old_data, dict):
            old_data = {}
        items: list[str] = []
        for key, label in labels.items():
            if key not in data:
                continue
            value = data[key]
            if old_data.get(key, _MISSING) == value:
                continue
            if section == "translation" and key in ("prompt", "glossary"):
                items.append(label)
            else:
                items.append(f"{label}={_format_value(value)}")
        return items

    def _apply_values(self, values: dict) -> None:
        applied: list[str] = []
        state_updates: dict = {}
        old = self._last_values if isinstance(self._last_values, dict) else {}
        try:
            dry_run = values.get("dry_run")
            if isinstance(dry_run, bool) and self.sender is not None:
                self.sender.apply_hot({"dry_run": dry_run})
                state_updates["dry_run"] = dry_run
                applied += self._diff(
                    None, {"dry_run": "试运行"}, values, old
                )

            keep_waiting = values.get("keep_waiting")
            if isinstance(keep_waiting, bool):
                self.keep_waiting = keep_waiting
                if keep_waiting:
                    self.shutdown_after_live = False
                    state_updates["shutdown_after_live"] = False
                state_updates["keep_waiting"] = keep_waiting
                applied += self._diff(
                    None, {"keep_waiting": "结束后继续等待"}, values, old
                )

            shutdown_after_live = values.get("shutdown_after_live")
            if isinstance(shutdown_after_live, bool):
                self.shutdown_after_live = shutdown_after_live
                if shutdown_after_live:
                    self.keep_waiting = False
                    state_updates["keep_waiting"] = False
                state_updates["shutdown_after_live"] = shutdown_after_live
                applied += self._diff(
                    None,
                    {"shutdown_after_live": "下播后关机"},
                    values,
                    old,
                )

            poll = _number(values, "poll_interval_seconds")
            if poll is not None and self.room_monitor is not None:
                self.room_monitor.apply_hot(
                    {"poll_interval_seconds": poll}
                )
                state_updates["poll_interval_seconds"] = poll
                applied += self._diff(
                    None,
                    {"poll_interval_seconds": "轮询间隔"},
                    values,
                    old,
                )

            wait = _number(values, "max_wait_for_live_seconds")
            if wait is not None:
                self.max_wait_seconds = int(wait)
                if self.room_monitor is not None:
                    self.room_monitor.apply_hot(
                        {"max_wait_for_live_seconds": wait}
                    )
                state_updates["max_wait_for_live_seconds"] = int(wait)
                applied += self._diff(
                    None,
                    {"max_wait_for_live_seconds": "最长等待"},
                    values,
                    old,
                )

            danmaku = values.get("danmaku")
            if isinstance(danmaku, dict):
                if self.sender is not None:
                    self.sender.apply_hot(danmaku)
                if self.pipeline is not None:
                    self.pipeline.apply_hot_danmaku(danmaku)
                state_updates["danmaku"] = dict(danmaku)
                applied += self._diff(
                    "danmaku", _DANMAKU_LABELS, danmaku, old
                )

            vad = values.get("vad")
            if isinstance(vad, dict) and self.pipeline is not None:
                self.pipeline.vad.apply_hot(vad)
                pipeline_config = getattr(self.pipeline, "config", None)
                if isinstance(pipeline_config, dict):
                    pipeline_config.setdefault("vad", {}).update(vad)
                state_updates["vad"] = dict(vad)
                applied += self._diff("vad", _VAD_LABELS, vad, old)

            skip_lines = values.get("skip_lines")
            if isinstance(skip_lines, dict):
                if self.pipeline is not None:
                    self.pipeline.apply_hot_skip_lines(skip_lines)
                state_updates["skip_lines"] = dict(skip_lines)
                applied += self._diff(
                    "skip_lines", _SKIP_LINE_LABELS, skip_lines, old
                )

            voice_filter = values.get("voice_filter")
            if isinstance(voice_filter, dict):
                apply_vf = getattr(
                    self.pipeline, "apply_hot_voice_filter", None
                )
                if callable(apply_vf):
                    apply_vf(voice_filter)
                state_updates["voice_filter"] = dict(voice_filter)
                applied += self._diff(
                    "voice_filter",
                    _VOICE_FILTER_LABELS,
                    voice_filter,
                    old,
                )

            translation = values.get("translation")
            if isinstance(translation, dict):
                if not self._scheme_matches(translation):
                    log.info(
                        "热更新跳过翻译参数：方案、模型或 API 地址"
                        "与当前运行的不一致"
                    )
                else:
                    if self.translator is not None:
                        self.translator.apply_hot(translation)
                    if self.pipeline is not None:
                        turns = _number(translation, "context_turns")
                        if turns is not None:
                            self.pipeline.context_turns = max(0, int(turns))

                    prompt = translation.get("prompt")
                    glossary = translation.get("glossary")
                    room_matches = (
                        self._room_id is None
                        or int(self._room_id) == int(self.room_id)
                    )
                    if isinstance(prompt, str) or isinstance(glossary, str):
                        if self.translator is not None:
                            self.translator.system_prompt = (
                                build_system_prompt(
                                    prompt
                                    if isinstance(prompt, str)
                                    else "",
                                    glossary
                                    if isinstance(
                                        glossary, str
                                    ) and room_matches
                                    else "",
                                )
                            )
                    state_updates["translation"] = {
                        key: value
                        for key, value in translation.items()
                        if key not in ("prompt", "glossary")
                    }
                    if isinstance(prompt, str):
                        state_updates["prompt"] = prompt
                    if isinstance(glossary, str) and room_matches:
                        state_updates["glossary"] = glossary
                    labels = dict(_TRANSLATION_LABELS)
                    if not room_matches:
                        labels.pop("glossary", None)
                    applied += self._diff(
                        "translation", labels, translation, old
                    )
        except Exception as exc:
            log.warning("热更新应用失败: %s", exc, exc_info=True)
            return
        if state_updates:
            try:
                update_running_state(self.path.parents[1], state_updates)
            except OSError as exc:
                log.warning("更新运行中设置失败: %s", exc)
        self._last_values = json.loads(
            json.dumps(values, ensure_ascii=False)
        )
        if applied:
            log.info("热更新已应用：%s", "、".join(applied))
        else:
            log.info("热更新已应用：可热更新参数无变化")
