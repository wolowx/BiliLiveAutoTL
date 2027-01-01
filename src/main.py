# -*- coding: utf-8 -*-
"""主流程：等待开播 → 拉流 → VAD → ASR → 翻译 → 发弹幕。"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import AsyncIterator, Awaitable, Callable
from urllib.parse import urlparse

CODE_DIR = Path(__file__).resolve().parents[1]
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))


def resolve_base_dir(code_dir: Path, env=None) -> Path:
    """AUTOTL_BASE_DIR 可指向隔离的配置/数据目录，用于并行试运行。"""
    source = env if env is not None else os.environ
    raw = str(source.get("AUTOTL_BASE_DIR") or "").strip()
    if not raw:
        return Path(code_dir)
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = Path(code_dir) / path
    return path.resolve()


ROOT = resolve_base_dir(CODE_DIR)

# 尽早摆好 CMD 窗口，避免先出现在旧位置再跳过去。
from src.window_placement import start_console_tracker  # noqa: E402

start_console_tracker(ROOT)

from src.asr_client import AsrClient, AsrError, start_asr_worker  # noqa: E402
from src.audio_stats import recommend_from_levels  # noqa: E402
from src.config import ConfigError, load_config  # noqa: E402
from src.credential_store import LoginError  # noqa: E402
from src.desktop_subtitle import (  # noqa: E402
    SubtitleHost,
    ensure_subtitle_period,
)
from src.danmaku_sender import (  # noqa: E402
    DanmakuSender,
    SendAuthError,
    SendTransientError,
)
from src.hot_reload import HotReloader, hot_path  # noqa: E402
from src.lock import SingleInstanceLock  # noqa: E402
from src.logging_setup import setup_logging  # noqa: E402
from src.login import ensure_login  # noqa: E402
from src.notifier import Notifier  # noqa: E402
from src.ollama_manager import OllamaManager, OllamaStartError  # noqa: E402
from src.room_monitor import RoomMonitor  # noqa: E402
from src.running_state import write_running_state  # noqa: E402
from src.sleep_guard import SleepGuard  # noqa: E402
from src.skip_lines import (  # noqa: E402
    SkipLineFilter,
    format_skip_log,
)
from src.stream_source import (  # noqa: E402
    build_ffmpeg_cmd,
    collect_stderr_tail,
    ffmpeg_version,
    format_stderr_tail,
    get_audio_stream,
    get_lower_quality_stream,
    iter_audio_with_quality,
    iter_pcm_chunks,
    resolve_ffmpeg,
)
from src.text_split import (  # noqa: E402
    format_texts,
    has_translatable_content,
    is_model_meta,
    is_runaway_repetition,
)
from src.version import describe_version  # noqa: E402
from src.transcript_logger import TranscriptLogger  # noqa: E402
from src.translator import (  # noqa: E402
    TranslationAuthError,
    TranslationError,
    Translator,
)
from src.vad import EnergyVad  # noqa: E402
from src.voice_filter import VoiceFilter  # noqa: E402
from src.watchdog import Watchdog  # noqa: E402

log = logging.getLogger("autotl.main")

DATA_DIR = ROOT / "data"

_EDGE_PUNCTUATION = "。！？!?、，,.;；:：…~～\"'“”‘’（）()【】[]『』〈〉《》"


def normalize_repeat_text(text: str) -> str:
    """去掉空白和首尾标点，用于判断两条译文是否算同一句。"""
    return "".join(str(text).split()).strip(_EDGE_PUNCTUATION)


class PipelineError(Exception):
    pass


class PipelineFatalError(PipelineError):
    pass


class PipelineStopped(PipelineError):
    """已确认下播，正常停止管线。"""


class TranslationFatalError(PipelineError):
    pass


_END = object()


@dataclass
class Deps:
    notifier: object
    transcript: object
    asr: object
    translator: object
    sender: object
    room_monitor: object
    audio_source: Callable[[], AsyncIterator[bytes]]
    sleep: Callable[[float], Awaitable[None]]
    fatal_event: asyncio.Event | None = None
    audio_status_path: Path | None = None
    start_services: Callable[[], Awaitable[None]] | None = None
    stop_services: Callable[[], Awaitable[None]] | None = None
    hot: object | None = None
    subtitle: object | None = None
    session_live_seen: bool = False
    started_notified: bool = False
    audio_session_end: bool = False
    offline_confirmed: bool = False
    shutdown_requested: bool = False
    base_dir: Path | None = None


# 2026-12-06 全量转录统计：正常译文最多 3 段（36155 条中仅 8 条），
# 4 段及以上全部是模型复读或翻译说明。超过 3 段直接整条丢弃。
_MAX_DANMAKU_PARTS = 3


class Pipeline:
    def __init__(self, config: dict, deps: Deps):
        self.config = config
        self.deps = deps
        self.vad = EnergyVad(config)
        self.context: list[tuple[str, str]] = []
        self.context_turns = int(
            (config.get("translation") or {}).get("context_turns", 3)
        )
        dcfg = config.get("danmaku") or {}
        self.fmt = dict(
            prefix=str(dcfg.get("prefix", "【")),
            suffix=str(dcfg.get("suffix", "】")),
            max_length=int(dcfg.get("max_length", 40)),
            min_length=int(dcfg.get("min_length", 2)),
            strip_period=bool(dcfg.get("strip_period", True)),
        )
        self.translation_failures = 0
        self.translation_cooldowns = 0
        self.repeat_guard_enabled = bool(
            dcfg.get("repeat_guard_enabled", True)
        )
        self.repeat_guard_min_length = max(
            1, int(dcfg.get("repeat_guard_min_length", 6))
        )
        self.repeat_guard_max_consecutive = max(
            1, int(dcfg.get("repeat_guard_max_consecutive", 2))
        )
        self.repeat_guard_reset_after = max(
            1, int(dcfg.get("repeat_guard_reset_after", 3))
        )
        self._repeat_key: str | None = None
        self._repeat_count = 0
        self._repeat_blocked = 0
        skip_cfg = config.get("skip_lines")
        self.skip_filter = SkipLineFilter(
            Path(deps.base_dir) if deps.base_dir is not None else ROOT,
            int(config.get("room_id") or 0),
            skip_cfg if isinstance(skip_cfg, dict) else {},
        )
        audio_cfg = config.get("audio") or {}
        self.audio_stall_seconds = float(audio_cfg.get("stall_seconds", 5.0))
        self.sample_rate = int(audio_cfg.get("sample_rate", 16000))
        self.channels = int(audio_cfg.get("channels", 1))
        vf_cfg = config.get("voice_filter")
        self.voice_filter = VoiceFilter(
            Path(deps.base_dir) if deps.base_dir is not None else ROOT,
            int(config.get("room_id") or 0),
            vf_cfg if isinstance(vf_cfg, dict) else {},
            sample_rate=self.sample_rate,
        )
        self.max_reconnect_attempts = max(
            1, int(config.get("max_audio_reconnect_attempts", 8))
        )
        self.status_path = deps.audio_status_path
        self._last_status_write = 0.0

    def apply_hot_skip_lines(self, values: dict) -> None:
        if not isinstance(values, dict):
            return
        self.skip_filter.apply_config(values)
        section = self.config.setdefault("skip_lines", {})
        if isinstance(section, dict):
            for key in (
                "enabled",
                "auto_detect",
                "repeat_threshold",
                "min_length",
                "similarity_threshold",
                "log_skipped",
                "session_only",
            ):
                if key in values:
                    section[key] = values[key]

    def apply_hot_voice_filter(self, values: dict) -> None:
        if not isinstance(values, dict):
            return
        self.voice_filter.apply_hot(values)
        section = self.config.setdefault("voice_filter", {})
        if isinstance(section, dict):
            for key in (
                "enable_vocal_separation",
                "feed_denoised_to_asr",
                "enable_voiceprint",
                "similarity_threshold",
            ):
                if key in values:
                    section[key] = values[key]

    def apply_hot_danmaku(self, values: dict) -> None:
        """热更新弹幕格式和重复拦截；下一句开始使用。"""
        if not isinstance(values, dict):
            return
        self.config.setdefault("danmaku", {}).update(values)
        for key in ("prefix", "suffix"):
            value = values.get(key)
            if isinstance(value, str):
                self.fmt[key] = value
        for key in ("max_length", "min_length"):
            value = values.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                self.fmt[key] = max(1, value)
        strip = values.get("strip_period")
        if isinstance(strip, bool):
            self.fmt["strip_period"] = strip
        enabled = values.get("repeat_guard_enabled")
        if isinstance(enabled, bool):
            self.repeat_guard_enabled = enabled
        for key, attr in (
            ("repeat_guard_min_length", "repeat_guard_min_length"),
            ("repeat_guard_max_consecutive", "repeat_guard_max_consecutive"),
            ("repeat_guard_reset_after", "repeat_guard_reset_after"),
        ):
            value = values.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                setattr(self, attr, max(1, value))

    async def run(self) -> None:
        queue: asyncio.Queue = asyncio.Queue(maxsize=50)
        producer = asyncio.create_task(self._produce(queue))
        try:
            while True:
                item = await queue.get()
                if item is _END:
                    for utterance in self.vad.flush():
                        await self._handle(utterance)
                    return
                if isinstance(item, BaseException):
                    raise item
                main_pcm, detect_pcm = self.voice_filter.process_chunk(item)
                utterances = (
                    self.vad.feed(main_pcm)
                    if detect_pcm is None
                    else self.vad.feed(main_pcm, detect_pcm)
                )
                for utterance in utterances:
                    await self._handle(utterance)
                self._write_status_if_due()
        finally:
            producer.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await producer
            with contextlib.suppress(Exception):
                self.skip_filter.flush()

    async def _produce(self, queue: asyncio.Queue) -> None:
        attempts = 0
        while True:
            delivered = 0.0
            try:
                self.voice_filter.reset_stream()
                async for chunk in self._iter_audio():
                    delivered += self._chunk_seconds(chunk)
                    if delivered >= 10.0:
                        # 只有持续健康音频才重置重连计数；单块抖动不会重置
                        attempts = 0
                    self._put_latest(queue, chunk)
                live = await self._room_live()
                if live is False:
                    self._put_terminal(queue, _END)
                    return
                raise ConnectionError("直播流结束")
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                live = await self._room_live()
                if live is False:
                    if attempts >= self.max_reconnect_attempts:
                        self._stop_confirmed_offline(queue)
                    else:
                        self._put_terminal(queue, _END)
                    return
                attempts += 1
                if attempts > self.max_reconnect_attempts:
                    # 重连预算用完，再查一次；确认下播就正常停止，否则按错误退出。
                    live = await self._room_live()
                    if live is False:
                        self._stop_confirmed_offline(queue)
                    else:
                        keep_waiting, shutdown_after_live = _end_actions(
                            self.config, getattr(self.deps, "hot", None)
                        )
                        if keep_waiting or shutdown_after_live:
                            action = (
                                "等待下次开播"
                                if keep_waiting
                                else "退出并关机"
                            )
                            log.warning(
                                "音频连续 %d 次重连失败；按本场结束处理，%s",
                                self.max_reconnect_attempts,
                                action,
                            )
                            self.deps.audio_session_end = True
                            self.deps.offline_confirmed = True
                            self.deps.notifier.notify(
                                "live_end",
                                "本场结束",
                                f"音频重连失败，{action}",
                            )
                            self._put_terminal(
                                queue,
                                PipelineStopped(
                                    "音频重连失败，按本场结束处理"
                                ),
                            )
                        else:
                            log.warning(
                                "音频连续 %d 次重连失败，停止机器人",
                                self.max_reconnect_attempts,
                            )
                            self.deps.notifier.notify(
                                "pipeline_error",
                                "音频中断",
                                f"连续 {self.max_reconnect_attempts} 次重连失败，退出",
                            )
                            self._put_terminal(
                                queue, PipelineFatalError(str(exc))
                            )
                    return
                log.warning(
                    "音频中断（%d/%d），重连: %s",
                    attempts,
                    self.max_reconnect_attempts,
                    exc,
                )
                await self.deps.sleep(2.0 ** (attempts - 1))

    async def _iter_audio(self):
        agen = self.deps.audio_source().__aiter__()
        try:
            while True:
                try:
                    chunk = await asyncio.wait_for(
                        agen.__anext__(), timeout=self.audio_stall_seconds
                    )
                except StopAsyncIteration:
                    return
                yield chunk
        finally:
            with contextlib.suppress(Exception):
                await agen.aclose()

    async def _room_live(self) -> bool | None:
        refresh = getattr(self.deps.room_monitor, "refresh", None)
        if refresh is None:
            return None
        try:
            return await refresh()
        except Exception as exc:
            log.warning("刷新直播间状态失败: %s", exc)
            return None

    def _chunk_seconds(self, chunk: bytes) -> float:
        return len(chunk) / max(1, self.sample_rate * 2 * self.channels)

    @staticmethod
    def _put_latest(queue: asyncio.Queue, chunk: bytes) -> None:
        if queue.full():
            with contextlib.suppress(asyncio.QueueEmpty):
                queue.get_nowait()
        with contextlib.suppress(asyncio.QueueFull):
            queue.put_nowait(chunk)

    @staticmethod
    def _put_terminal(queue: asyncio.Queue, item) -> None:
        while not queue.empty():
            with contextlib.suppress(asyncio.QueueEmpty):
                queue.get_nowait()
        with contextlib.suppress(asyncio.QueueFull):
            queue.put_nowait(item)

    def _write_status_if_due(self) -> None:
        if self.status_path is None:
            return
        now = time.monotonic()
        if now - self._last_status_write < 1.0:
            return
        stats = self.vad.stats()
        if stats is None:
            return
        self._last_status_write = now
        audio_cfg = self.config.get("audio") or {}
        vad_cfg = self.config.get("vad") or {}
        gain_db = float(audio_cfg.get("gain_db", 0.0))
        recommendations = recommend_from_levels(
            stats["percentiles_dbfs"],
            stats["peak_dbfs"],
            gain_db,
        )
        payload = {
            "ok": True,
            "room_id": self.config.get("room_id"),
            "timestamp": time.time(),
            **stats,
            **recommendations,
            "current": {
                "gain_db": gain_db,
                "vad_mode": str(vad_cfg.get("mode", "adaptive")),
                "noise_margin_db": float(
                    vad_cfg.get("noise_margin_db", 5.0)
                ),
                "absolute_floor_dbfs": float(
                    vad_cfg.get("absolute_floor_dbfs", -55.0)
                ),
            },
        }
        path = Path(self.status_path)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            tmp.replace(path)
        except OSError as exc:
            log.debug("写入音频状态失败: %s", exc)

    def _stop_confirmed_offline(self, queue: asyncio.Queue) -> None:
        self.deps.offline_confirmed = True
        log.info(
            "音频连续 %d 次重连失败，已确认下播，停止翻译",
            self.max_reconnect_attempts,
        )
        self.deps.notifier.notify(
            "live_end",
            "已确认下播",
            "音频重连失败，机器人停止翻译",
        )
        self._put_terminal(queue, PipelineStopped("已确认下播"))

    async def _handle(self, utterance) -> None:
        if not await self.voice_filter.verify_utterance_async(utterance):
            return
        pcm = (utterance * 32767.0).clip(-32768, 32767).astype("<i2").tobytes()
        try:
            text = await self.deps.asr.transcribe(pcm)
        except Exception as exc:
            log.warning("ASR 失败: %s", exc)
            return
        text = (text or "").strip()
        if not text or not has_translatable_content(text):
            if text:
                log.debug("跳过无有效内容的识别结果: %r", text)
            return

        decision = self.skip_filter.evaluate(text)
        if decision is not None:
            message = format_skip_log(text, decision)
            if self.skip_filter.log_skipped:
                log.info("%s", message)
            else:
                log.debug("%s", message)
            return

        translated = await self._translate(text)
        if not translated:
            return
        if is_model_meta(translated):
            log.info("跳过说明性译文: %s", translated)
            return
        parts = format_texts(translated, **self.fmt)
        if self._block_abnormal_translation(translated, parts):
            return
        if self._block_repeated_translation(text, translated):
            return

        self.skip_filter.remember_translation(text, translated)
        subtitle = getattr(self.deps, "subtitle", None)
        if subtitle is not None:
            display_text = ensure_subtitle_period(
                getattr(self.deps.translator, "last_raw_translation", "")
                or translated
            )
            with contextlib.suppress(Exception):
                subtitle.push(text, display_text)
        await self.deps.sender.enqueue(translated)
        self.deps.transcript.log(text, translated, parts)

        self.context.append((text, translated))
        if self.context_turns > 0:
            self.context = self.context[-self.context_turns :]
        else:
            self.context = []

    def _clear_context_after_abnormal(self) -> None:
        """异常译文出现一次就清空上下文，避免旧内容继续诱发复读。"""
        if self.context:
            log.warning("异常译文后清空上下文（%d 条）", len(self.context))
            self.context.clear()
        self._repeat_key = None
        self._repeat_count = 0
        self._repeat_blocked = 0

    def _block_abnormal_translation(
        self, translated: str, parts: list[str]
    ) -> bool:
        """拦截分段过多或模型复读的译文，整条不发送、不写上下文。"""
        if len(parts) > _MAX_DANMAKU_PARTS:
            log.warning(
                "拦截异常长译文（%d 段）: %s",
                len(parts),
                translated[:60],
            )
            self.deps.notifier.notify(
                "repeat_translation",
                "已拦截异常译文",
                f"分段过多（{len(parts)} 段），已停止发送：{translated[:20]}",
            )
            self._clear_context_after_abnormal()
            return True
        if is_runaway_repetition(translated):
            log.warning("拦截异常复读译文: %s", translated[:60])
            self.deps.notifier.notify(
                "repeat_translation",
                "已拦截异常译文",
                f"疑似复读，已停止发送：{translated[:20]}",
            )
            self._clear_context_after_abnormal()
            return True
        return False

    def _block_repeated_translation(self, text: str, translated: str) -> bool:
        """连续出现同一句译文时拦截，避免翻译模型陷入复读刷屏。"""
        if not self.repeat_guard_enabled:
            return False

        key = normalize_repeat_text(translated)
        if len(key) < self.repeat_guard_min_length:
            self._repeat_key = None
            self._repeat_count = 0
            self._repeat_blocked = 0
            return False

        if key == self._repeat_key:
            self._repeat_count += 1
        else:
            self._repeat_key = key
            self._repeat_count = 1
            self._repeat_blocked = 0

        if self._repeat_count <= self.repeat_guard_max_consecutive:
            return False

        self._repeat_blocked += 1
        log.warning(
            "拦截重复译文（连续第 %d 次）: %s | 原文: %s",
            self._repeat_count,
            translated,
            text,
        )
        self.deps.notifier.notify(
            "repeat_translation",
            "已拦截重复译文",
            f"连续第 {self._repeat_count} 次，已停止发送：{translated[:20]}",
        )

        before = len(self.context)
        self.context = [
            pair
            for pair in self.context
            if normalize_repeat_text(pair[1]) != key
        ]
        removed = before - len(self.context)
        if removed:
            log.warning("已从上下文移除重复译文 %d 条", removed)

        if self._repeat_blocked >= self.repeat_guard_reset_after:
            self.context.clear()
            log.warning(
                "重复译文已连续拦截 %d 次，清空上下文",
                self._repeat_blocked,
            )
            self._repeat_blocked = 0
        return True

    async def _translate(self, text: str) -> str:
        for attempt in range(2):
            try:
                result = await self.deps.translator.translate(text, self.context)
                self.translation_failures = 0
                return result
            except TranslationAuthError:
                self.deps.notifier.notify(
                    "translation_failure",
                    "翻译认证失败",
                    "请检查 API Key / 模型配置",
                )
                raise TranslationFatalError("翻译认证失败")
            except TranslationError as exc:
                if attempt == 0:
                    wait = exc.retry_after if exc.retry_after is not None else 1.0
                    await self.deps.sleep(wait)
                    continue
                self.translation_failures += 1
                log.warning(
                    "翻译失败（连续 %d 次）: %s",
                    self.translation_failures,
                    exc,
                )
                if self.translation_failures >= 5:
                    self.translation_cooldowns += 1
                    if self.translation_cooldowns >= 3:
                        self.deps.notifier.notify(
                            "translation_failure",
                            "翻译停止",
                            "连续失败，已停止",
                        )
                        raise TranslationFatalError("翻译连续失败")
                    self.deps.notifier.notify(
                        "translation_failure",
                        "翻译暂停",
                        "连续失败，暂停 60 秒",
                    )
                    await self.deps.sleep(60)
                    self.translation_failures = 0
                return ""
        return ""


def _end_actions(config: dict, hot=None) -> tuple[bool, bool]:
    """返回 (结束后继续等待, 下播后关机)。"""
    if hot is not None:
        keep_waiting = bool(getattr(hot, "keep_waiting", False))
        shutdown = bool(getattr(hot, "shutdown_after_live", False))
    else:
        keep_waiting = bool(config.get("keep_waiting", False))
        shutdown = bool(config.get("shutdown_after_live", False))
    return keep_waiting, shutdown


def _live_end_message(config: dict, hot=None) -> str:
    keep_waiting, shutdown = _end_actions(config, hot)
    if keep_waiting:
        return "机器人继续等待下次开播"
    if shutdown:
        return "机器人退出并关机"
    return "机器人退出"


async def run(config: dict, deps: Deps) -> int:
    notifier = deps.notifier
    if not deps.started_notified:
        if getattr(deps.sender, "dry_run", config.get("dry_run", True)):
            notifier.notify("dry_run", "试运行模式", "不会真的发弹幕")
        else:
            notifier.notify("startup", "机器人已启动", "等待开播")
        deps.started_notified = True

    sender_task = None
    fatal_task = None
    offline_task = None
    pipeline_task = None
    try:
        live = await deps.room_monitor.wait_for_live()
        if not live:
            log.info("等待开播超时，退出")
            return 0
        deps.session_live_seen = True

        # 等待期间不加载 ASR/不启动发送队列和看门狗；
        # 确认开播后才启动，避免空等时占显存和内存。
        if deps.start_services is not None:
            await deps.start_services()
        sender_task = asyncio.create_task(deps.sender.run())
        if deps.fatal_event is not None:
            fatal_task = asyncio.create_task(deps.fatal_event.wait())

        notifier.notify("live_start", "主播开播了", "开始翻译")
        offline_task = asyncio.create_task(deps.room_monitor.wait_until_offline())
        pipeline = Pipeline(config, deps)
        if deps.hot is not None:
            deps.hot.attach_pipeline(pipeline)
        pipeline_task = asyncio.create_task(pipeline.run())

        wait_set = {sender_task, offline_task, pipeline_task}
        if fatal_task is not None:
            wait_set.add(fatal_task)
        done, pending = await asyncio.wait(
            wait_set, return_when=asyncio.FIRST_COMPLETED
        )

        if fatal_task is not None and fatal_task in done:
            log.error("看门狗耗尽重试，停止")
            notifier.notify(
                "pipeline_error", "组件停止", "看门狗连续重启失败，机器人停止"
            )
            await _cancel_tasks(pending)
            return 5

        if sender_task in done:
            exc = _task_exception(sender_task)
            if exc is not None:
                log.error("发送队列异常: %s", exc)
                await _cancel_tasks(pending)
                return 5
            code = int(getattr(deps.sender, "exit_code", 0) or 0)
            await _cancel_tasks(pending)
            return code

        if offline_task in done:
            exc = _task_exception(offline_task)
            if exc is not None:
                log.error("直播间状态异常: %s", exc)
                notifier.notify(
                    "pipeline_error",
                    "直播间状态异常",
                    f"{type(exc).__name__}: {exc}",
                )
                await _cancel_tasks(pending)
                return 5
            deps.offline_confirmed = True
            notifier.notify(
                "live_end", "主播下播",
                _live_end_message(config, deps.hot),
            )
            await _cancel_tasks(pending)
            return int(getattr(deps.sender, "exit_code", 0) or 0)

        # 管线结束
        exc = _task_exception(pipeline_task)
        if exc is not None:
            if isinstance(exc, PipelineStopped):
                log.info("%s，停止翻译", exc)
                await _cancel_tasks(pending)
                return 0
            if isinstance(exc, TranslationFatalError):
                await _cancel_tasks(pending)
                return 7
            if isinstance(exc, PipelineFatalError):
                await _cancel_tasks(pending)
                return 5
            log.error("管线异常: %s", exc)
            await _cancel_tasks(pending)
            return 5

        # 直播流正常结束：不要立刻退出，等房间状态机走完 10 分钟下播宽限；
        # 等待期间发送队列/看门狗仍可能先结束，不能只等 offline_task
        log.info("直播流结束，等待下播确认")
        wait_set = {sender_task, offline_task}
        if fatal_task is not None:
            wait_set.add(fatal_task)
        done, _ = await asyncio.wait(
            wait_set, return_when=asyncio.FIRST_COMPLETED
        )

        if fatal_task is not None and fatal_task in done:
            log.error("看门狗耗尽重试，停止")
            notifier.notify(
                "pipeline_error", "组件停止", "看门狗连续重启失败，机器人停止"
            )
            return 5

        if sender_task in done:
            exc = _task_exception(sender_task)
            if exc is not None:
                log.error("发送队列异常: %s", exc)
                return 5
            return int(getattr(deps.sender, "exit_code", 0) or 0)

        exc = _task_exception(offline_task)
        if exc is not None:
            log.error("直播间状态异常: %s", exc)
            notifier.notify(
                "pipeline_error",
                "直播间状态异常",
                f"{type(exc).__name__}: {exc}",
            )
            return 5
        deps.offline_confirmed = True
        notifier.notify(
            "live_end", "主播下播", _live_end_message(config, deps.hot)
        )
        return int(getattr(deps.sender, "exit_code", 0) or 0)
    finally:
        for task in (offline_task, pipeline_task, fatal_task):
            if task is not None and not task.done():
                task.cancel()
        with contextlib.suppress(Exception):
            await deps.sender.stop()
        if sender_task is not None:
            try:
                await asyncio.wait_for(sender_task, timeout=2)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                sender_task.cancel()
            except Exception:
                pass
        for task in (offline_task, pipeline_task, fatal_task):
            if task is not None:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        if deps.stop_services is not None:
            with contextlib.suppress(Exception):
                await deps.stop_services()


async def run_forever(config: dict, deps: Deps) -> int:
    """按配置在每场直播结束后继续等待下一场；等待时长沿用 max_wait。"""
    while True:
        deps.session_live_seen = False
        deps.audio_session_end = False
        deps.offline_confirmed = False
        code = await run(config, deps)
        hot = getattr(deps, "hot", None)
        keep_waiting, shutdown_after_live = _end_actions(config, hot)
        if (
            code == 0
            and deps.session_live_seen
            and deps.offline_confirmed
            and shutdown_after_live
            and not keep_waiting
        ):
            deps.shutdown_requested = True
            log.info("直播已结束，准备关机")
            return 0
        if code != 0 or not keep_waiting or not deps.session_live_seen:
            return code
        if deps.audio_session_end:
            offline_timeout = max(
                60.0,
                float(config.get("offline_exit_seconds", 600) or 600),
            )
            log.info(
                "音频无法恢复，先等直播间下线（最多 %.0f 秒），再等下一场",
                offline_timeout,
            )
            wait_offline = getattr(
                deps.room_monitor, "wait_until_not_live", None
            )
            if callable(wait_offline):
                with contextlib.suppress(Exception):
                    await wait_offline(timeout_seconds=offline_timeout)
            deps.audio_session_end = False
        max_wait = int(
            hot.max_wait_seconds
            if hot is not None
            else (config.get("max_wait_for_live_seconds", 7200) or 7200)
        )
        log.info(
            "直播结束，继续等待下次开播（最多 %d 分钟）",
            max(1, max_wait // 60),
        )
        reset = getattr(deps.sender, "reset", None)
        if callable(reset):
            reset()


async def _cancel_tasks(tasks) -> None:
    tasks = list(tasks)
    for task in tasks:
        if not task.done():
            task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)


def _task_exception(task) -> BaseException | None:
    if task.cancelled():
        return None
    try:
        return task.exception()
    except Exception:
        return None


async def _ensure_asr_ready(asr_service, preloaded: bool) -> None:
    """启动开播后的 ASR：预加载过就复用，死了就重启，否则现在启动。"""
    if preloaded:
        if not asr_service.alive():
            await asr_service.restart()
    else:
        asr_service.start()


class AsrService:
    """让看门狗可以替换掉死掉/卡死的 ASR 子进程。"""

    def __init__(
        self,
        cfg: dict,
        heartbeat_interval: float = 10.0,
        heartbeat_timeout: float = 5.0,
    ):
        self.cfg = cfg
        self.proc = None
        self.client = None
        self.heartbeat_interval = float(heartbeat_interval)
        self.heartbeat_timeout = float(heartbeat_timeout)
        self._heartbeat_task: asyncio.Task | None = None
        self._transcribe_failures = 0
        self._restart_lock = asyncio.Lock()

    def _start_process(self) -> None:
        self.proc = start_asr_worker(self.cfg)
        self.client = AsrClient("127.0.0.1", self.proc.asr_port, timeout=60)

    def start(self) -> None:
        self._start_process()
        self._heartbeat_task = asyncio.create_task(self._heartbeat())

    async def transcribe(self, pcm: bytes) -> str:
        if self.client is None:
            raise AsrError("ASR 未启动")
        try:
            result = await self.client.transcribe(pcm)
            self._transcribe_failures = 0
            return result
        except Exception:
            self._transcribe_failures += 1
            if self._transcribe_failures >= 3:
                await self.restart()
                self._transcribe_failures = 0
            raise

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    async def restart(self) -> None:
        # 看门狗、心跳、转写失败都可能触发重启；串行化避免同时拉起两个子进程
        async with self._restart_lock:
            current = asyncio.current_task()
            await asyncio.to_thread(self._stop_process)
            await asyncio.to_thread(self._start_process)
            if self._heartbeat_task is not current:
                if self._heartbeat_task is not None:
                    self._heartbeat_task.cancel()
                self._heartbeat_task = asyncio.create_task(self._heartbeat())

    def _stop_process(self) -> None:
        proc = self.proc
        self.proc = None
        self.client = None
        if proc is None:
            return
        # Windows 的 venv python.exe 是启动器，真正跑模型的是它的子进程；
        # 只 terminate 启动器会留下占着显存的孤儿进程，必须按进程树结束。
        if os.name == "nt":
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                    check=False,
                )
            except Exception:
                pass
        if proc.poll() is None:
            with contextlib.suppress(Exception):
                proc.terminate()
        with contextlib.suppress(Exception):
            proc.wait(timeout=5)
        if proc.poll() is None:
            with contextlib.suppress(Exception):
                proc.kill()

    def stop(self) -> None:
        if self._heartbeat_task is not None:
            self._heartbeat_task.cancel()
            self._heartbeat_task = None
        self._stop_process()

    async def _heartbeat(self) -> None:
        misses = 0
        while True:
            await asyncio.sleep(self.heartbeat_interval)
            client = self.client
            if client is None:
                continue
            try:
                await asyncio.wait_for(
                    client.ping(), timeout=self.heartbeat_timeout
                )
                misses = 0
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                misses += 1
                log.warning("ASR 心跳失败（%d/3）: %s", misses, exc)
                if misses >= 3:
                    await self.restart()
                    misses = 0


def _classify_send_error(exc: Exception) -> Exception:
    code = getattr(exc, "code", None)
    status = getattr(exc, "status_code", None)
    text = str(exc)
    if code in (-101, -111, -403) or status in (401, 403):
        return SendAuthError(text)
    if any(key in text for key in ("登录", "csrf", "CSRF", "封禁", "禁言", "权限")):
        return SendAuthError(text)
    return SendTransientError(text)


class _CompositeLocalServices:
    """多个本地模型服务（例如 Ollama + 本机测试模型）的组合。"""

    def __init__(self, managers):
        self.managers = list(managers)

    async def stop(self) -> None:
        for manager in reversed(self.managers):
            with contextlib.suppress(Exception):
                await manager.stop()


def _uses_qwen_local_model(translation: dict, strata_cfg) -> bool:
    """只有当前翻译方案指向本机千问模型时才自动启动 Strata。"""
    if not isinstance(strata_cfg, dict):
        return False
    if not bool(strata_cfg.get("enabled", False)):
        return False
    scheme_id = str(translation.get("scheme_id") or "")
    if scheme_id in ("qwen4-local", "qwen4-local-test"):
        return True
    api = str(translation.get("api_base") or "")
    try:
        parsed = urlparse(api)
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    if host not in ("127.0.0.1", "localhost"):
        return False
    try:
        port = int(parsed.port or 0)
        target = int(strata_cfg.get("port") or 18080)
    except (TypeError, ValueError):
        return False
    return port == target


async def start_local_model_service(cfg: dict):
    """本地 Ollama / 千问模型：机器人负责启动；云端方案不启动。"""
    translation = cfg.get("translation") or {}
    managers = []
    if translation.get("scheme_type") == "ollama":
        manager = OllamaManager(cfg)
        await manager.ensure_running()
        managers.append(manager)
    strata_cfg = cfg.get("strata")
    if _uses_qwen_local_model(translation, strata_cfg):
        from src.strata_manager import StrataManager, StrataStartError

        strata = StrataManager(strata_cfg)
        try:
            await strata.ensure_running()
        except StrataStartError as exc:
            raise OllamaStartError(str(exc)) from exc
        managers.append(strata)
    if not managers:
        return None
    if len(managers) == 1:
        return managers[0]
    return _CompositeLocalServices(managers)


_RUNNING_DANMAKU_KEYS = (
    "send_interval_min_seconds",
    "send_interval_max_seconds",
    "prefix",
    "suffix",
    "max_length",
    "min_length",
    "strip_period",
    "repeat_guard_enabled",
    "repeat_guard_min_length",
    "repeat_guard_max_consecutive",
    "repeat_guard_reset_after",
)
_RUNNING_VAD_KEYS = (
    "mode",
    "energy_threshold",
    "noise_margin_db",
    "absolute_floor_dbfs",
    "max_speech_seconds",
    "silence_seconds",
)
_RUNNING_TRANSLATION_KEYS = (
    "scheme_id",
    "scheme_name",
    "scheme_type",
    "model",
    "api_base",
    "proxy",
    "temperature",
    "context_turns",
    "thinking_style",
    "streaming",
    "json_response",
    "no_system_role",
)


def running_state_values(cfg: dict) -> dict:
    """把机器人生效中的设置整理成快照；不含任何 Key 或凭据。"""
    danmaku = cfg.get("danmaku") or {}
    vad = cfg.get("vad") or {}
    translation = cfg.get("translation") or {}
    return {
        "room_id": int(cfg.get("room_id") or 0),
        "dry_run": bool(cfg.get("dry_run", True)),
        "preload_asr": bool(cfg.get("preload_asr", False)),
        "keep_waiting": bool(cfg.get("keep_waiting", False)),
        "shutdown_after_live": bool(
            cfg.get("shutdown_after_live", False)
        ),
        "poll_interval_seconds": int(cfg.get("poll_interval_seconds", 30)),
        "max_wait_for_live_seconds": int(
            cfg.get("max_wait_for_live_seconds", 7200)
        ),
        "gain_db": float((cfg.get("audio") or {}).get("gain_db", 0.0)),
        "danmaku": {
            key: danmaku[key]
            for key in _RUNNING_DANMAKU_KEYS
            if key in danmaku
        },
        "vad": {
            key: vad[key] for key in _RUNNING_VAD_KEYS if key in vad
        },
        "translation": {
            key: translation.get(key)
            for key in _RUNNING_TRANSLATION_KEYS
        },
        "skip_lines": {
            key: (cfg.get("skip_lines") or {}).get(key)
            for key in (
                "enabled",
                "auto_detect",
                "repeat_threshold",
                "min_length",
                "similarity_threshold",
                "log_skipped",
                "session_only",
            )
        },
        "voice_filter": {
            key: (cfg.get("voice_filter") or {}).get(key)
            for key in (
                "enable_vocal_separation",
                "feed_denoised_to_asr",
                "enable_voiceprint",
                "similarity_threshold",
            )
        },
        "prompt": str(translation.get("raw_prompt") or ""),
        "glossary": str(translation.get("raw_glossary") or ""),
    }


SHUTDOWN_DELAY_SECONDS = 30


def request_system_shutdown(
    delay_seconds: int = SHUTDOWN_DELAY_SECONDS, *, runner=None
) -> bool:
    """下播后延迟关机；仅在 Windows 生效，失败只记日志。"""
    if os.name != "nt":
        log.warning("当前系统不支持自动关机")
        return False
    if runner is None:
        runner = subprocess.run
    try:
        proc = runner(
            [
                "shutdown",
                "/s",
                "/t",
                str(int(delay_seconds)),
                "/c",
                "BiliLiveAutoTL: 直播已结束，即将关机",
            ],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
    except Exception as exc:
        log.warning("安排关机失败: %s", exc)
        return False
    code = getattr(proc, "returncode", 1)
    if code != 0:
        log.warning("安排关机失败: shutdown 返回 %s", code)
        return False
    log.info("已安排 %d 秒后关机（可用 shutdown /a 取消）", delay_seconds)
    return True


async def async_main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    try:
        cfg = load_config(ROOT)
    except ConfigError as exc:
        print(f"[config] {exc}", flush=True)
        return 2

    # 尽早记录热更新文件版本：启动过程中点保存的改动会在开始轮询后生效，
    # 更早的旧值不应用（启动参数以配置文件为准）。
    hot_reloader = HotReloader(hot_path(ROOT), config=cfg)
    hot_reloader.prime()

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    logger = setup_logging(DATA_DIR, cfg)
    logger.info("启动版本：%s", describe_version(ROOT))
    logger.info(
        "直播间：%s（试运行：%s）",
        cfg.get("room_id"),
        "是" if cfg.get("dry_run", True) else "否",
    )
    lock = SingleInstanceLock(DATA_DIR / "bot.lock")
    if not lock.acquire():
        print("[lock] 已经有一个实例在运行", flush=True)
        return 4

    # 记录本次启动实际使用的设置，设置窗口据此显示「运行中的值」。
    try:
        write_running_state(
            ROOT, running_state_values(cfg), pid=os.getpid()
        )
    except OSError as exc:
        log.warning("写入运行中设置失败: %s", exc)

    notifier = Notifier(cfg)
    asr_service = None
    ollama_service = None
    transcript = None
    watchdog = None
    watchdog_task = None
    subtitle_host = SubtitleHost(ROOT)
    subtitle_task = None
    sleep_guard = SleepGuard()
    shutdown_pending = False
    try:
        subtitle_host.start()
        subtitle_task = asyncio.create_task(subtitle_host.watch())
        cred = await ensure_login(
            cfg, notifier, interactive=False, base_dir=ROOT
        )
        from bilibili_api import live
        from bilibili_api.utils.danmaku import Danmaku

        room = live.LiveRoom(room_display_id=cfg["room_id"], credential=cred)

        async def get_room_info():
            return await room.get_room_info()

        room_monitor = RoomMonitor(cfg, get_room_info, notifier)

        asr_service = AsrService(cfg)
        preloaded_asr = bool(cfg.get("preload_asr", False))
        if preloaded_asr:
            # 用户选择提前预加载：等待开播期间就占显存，开播即可翻译。
            asr_service.start()
        ollama_service = await start_local_model_service(cfg)
        translator = Translator(cfg)

        async def send_danmaku(text: str) -> None:
            try:
                result = await room.send_danmaku(danmaku=Danmaku(text=text))
            except Exception as exc:
                raise _classify_send_error(exc) from exc

            code = result.get("code") if isinstance(result, dict) else None
            marker = None
            if isinstance(result, dict):
                extra = (result.get("mode_info") or {}).get("extra") or ""
                if extra:
                    try:
                        marker = json.loads(extra).get("send_from_me")
                    except Exception:
                        marker = None
            log.info("发送返回: code=%s send_from_me=%s", code, marker)

            if not isinstance(result, dict):
                raise SendTransientError("发送返回格式异常")
            if code not in (None, 0):
                raise SendTransientError(f"发送返回 code={code}")

        sender = DanmakuSender(cfg, send_danmaku, notifier)

        audio_cfg = cfg.get("audio") or {}
        chunk_bytes = int(
            int(audio_cfg.get("sample_rate", 16000))
            * float(audio_cfg.get("chunk_ms", 100))
            / 1000
            * 2
            * int(audio_cfg.get("channels", 1))
        )

        async def audio_source():
            log.info("正在获取直播流地址……")
            initial = await get_audio_stream(room, cred)
            ffmpeg = resolve_ffmpeg(cfg)
            log.info("ffmpeg：%s（%s）", ffmpeg, ffmpeg_version(ffmpeg))
            recheck_seconds = float(
                cfg.get("stream_quality_recheck_seconds", 60) or 0
            )

            async def open_stream(url: str):
                cmd = build_ffmpeg_cmd(ffmpeg, url, audio_cfg)
                stderr_tail: list[str] = []
                stderr_task = None
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                if proc.stderr is not None:
                    stderr_task = asyncio.create_task(
                        collect_stderr_tail(proc.stderr, stderr_tail)
                    )

                async def chunks():
                    try:
                        async for chunk in iter_pcm_chunks(
                            proc, chunk_bytes
                        ):
                            yield chunk
                    finally:
                        if proc.returncode is None:
                            with contextlib.suppress(Exception):
                                proc.terminate()
                                await asyncio.wait_for(
                                    proc.wait(), timeout=5
                                )
                        if proc.returncode is None:
                            with contextlib.suppress(Exception):
                                proc.kill()
                                await proc.wait()
                        if stderr_task is not None:
                            with contextlib.suppress(Exception):
                                await asyncio.wait_for(
                                    stderr_task, timeout=1
                                )
                            if not stderr_task.done():
                                stderr_task.cancel()
                        detail = format_stderr_tail(stderr_tail)
                        if detail:
                            bad = any(
                                marker in detail.lower()
                                for marker in (
                                    "error",
                                    "failed",
                                    "403",
                                    "404",
                                    "500",
                                    "502",
                                    "503",
                                    "timeout",
                                    "unavailable",
                                    "refused",
                                    "reset by peer",
                                )
                            )
                            if bad:
                                log.warning(
                                    "ffmpeg 退出（rc=%s），最后输出：%s",
                                    proc.returncode,
                                    detail,
                                )
                            else:
                                log.info(
                                    "ffmpeg 退出（rc=%s），最后输出：%s",
                                    proc.returncode,
                                    detail,
                                )
                        else:
                            log.info(
                                "ffmpeg 退出（rc=%s），无 stderr 输出",
                                proc.returncode,
                            )

                def stop():
                    if proc.returncode is None:
                        with contextlib.suppress(Exception):
                            proc.terminate()

                return chunks(), stop

            async def probe_lower(current_qn):
                return await get_lower_quality_stream(
                    room, cred, current_qn
                )

            async for chunk in iter_audio_with_quality(
                open_stream,
                initial,
                probe_lower,
                recheck_seconds=recheck_seconds,
            ):
                yield chunk

        watchdog = Watchdog(notifier)
        deps = Deps(
            notifier=notifier,
            transcript=None,
            asr=asr_service,
            translator=translator,
            sender=sender,
            room_monitor=room_monitor,
            audio_source=audio_source,
            sleep=asyncio.sleep,
            fatal_event=watchdog.fatal,
            audio_status_path=DATA_DIR / "audio_status.json",
            base_dir=ROOT,
            subtitle=subtitle_host,
        )

        async def start_services() -> None:
            nonlocal transcript, watchdog_task
            # 确认开播后：没预加载就现在加载；预加载过但子进程死了就重启。
            await _ensure_asr_ready(asr_service, preloaded_asr)
            transcript = TranscriptLogger(
                DATA_DIR,
                datetime.now().strftime("%Y%m%d_%H%M%S"),
                retention_days=int(
                    (cfg.get("logging") or {}).get(
                        "transcript_retention_days", 30
                    )
                ),
            )
            deps.transcript = transcript
            watchdog.reset()
            watchdog.register(
                "asr", asr_service.alive, asr_service.restart
            )
            watchdog_task = asyncio.create_task(watchdog.run())

        async def stop_services() -> None:
            nonlocal transcript, watchdog_task
            if watchdog_task is not None:
                watchdog_task.cancel()
                with contextlib.suppress(
                    asyncio.CancelledError, Exception
                ):
                    await watchdog_task
                watchdog_task = None
            await watchdog.stop()
            asr_service.stop()
            if transcript is not None:
                transcript.close()
                transcript = None
            deps.transcript = None

        deps.start_services = start_services
        deps.stop_services = stop_services
        hot_reloader.sender = sender
        hot_reloader.translator = translator
        hot_reloader.room_monitor = room_monitor
        deps.hot = hot_reloader
        hot_reloader.start()
        sleep_guard.start()

        result = await run_forever(cfg, deps)
        shutdown_pending = bool(getattr(deps, "shutdown_requested", False))
        return result
    except LoginError as exc:
        logger.error("登录失败: %s", exc)
        notifier.notify("auth_error", "登录失败", str(exc))
        return 3
    except AsrError as exc:
        logger.error("ASR 启动失败: %s", exc)
        notifier.notify("pipeline_error", "ASR 启动失败", str(exc))
        return 5
    except OllamaStartError as exc:
        logger.error("本地模型启动失败: %s", exc)
        notifier.notify("pipeline_error", "本地模型启动失败", str(exc))
        return 5
    except Exception as exc:
        logger.error("主流程异常: %s", exc, exc_info=True)
        notifier.notify("pipeline_error", "主流程异常", f"{type(exc).__name__}: {exc}")
        return 5
    finally:
        if subtitle_task is not None:
            subtitle_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await subtitle_task
        subtitle_host.stop()
        sleep_guard.stop()
        if hot_reloader is not None:
            await hot_reloader.stop()
        if watchdog is not None:
            await watchdog.stop()
        if watchdog_task is not None:
            watchdog_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await watchdog_task
        if asr_service is not None:
            asr_service.stop()
        if ollama_service is not None:
            await ollama_service.stop()
        if transcript is not None:
            transcript.close()
        lock.release()
        if shutdown_pending:
            if request_system_shutdown():
                notifier.notify(
                    "live_end",
                    "下播关机",
                    f"{SHUTDOWN_DELAY_SECONDS} 秒后关机"
                    "（shutdown /a 可取消）",
                )
            else:
                log.warning("自动关机未生效，机器人已退出")


def main() -> int:
    try:
        return asyncio.run(async_main())
    except KeyboardInterrupt:
        print("\n[exit] 已停止", flush=True)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
