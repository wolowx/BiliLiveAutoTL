# -*- coding: utf-8 -*-
"""系统声音试译：捕捉电脑播放声音，走同一套 VAD/ASR/翻译流程，只写日志，不发弹幕。"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
from pathlib import Path
from typing import AsyncIterator, Callable, Iterator

import numpy as np

from src.system_audio import iter_system_audio_16k

log = logging.getLogger("autotl.system_audio_test")

LOG_PREFIX = "【系统音频试译】"
EmitCallback = Callable[[dict], None]


def pcm16_from_float(audio: np.ndarray) -> bytes:
    """把 16kHz 单声道 float32 [-1, 1] 转成 s16le PCM 字节。"""
    samples = np.asarray(audio, dtype=np.float32)
    if samples.size == 0:
        return b""
    pcm = np.clip(samples, -1.0, 1.0) * 32767.0
    return np.rint(pcm).astype("<i2").tobytes()


class LogOnlyTranscript:
    """只记录日志的译文接收器；不创建 transcripts 文件，也不发送弹幕。"""

    def __init__(self, *, logger: logging.Logger | None = None, emit=None):
        self._logger = logger or log
        self._emit = emit

    def log(self, original: str, translation: str, sent: list[str]) -> None:
        original = str(original or "")
        translation = str(translation or "")
        self._logger.info("%s原文：%s", LOG_PREFIX, original)
        self._logger.info("%s译文：%s", LOG_PREFIX, translation)
        if self._emit is not None:
            with contextlib.suppress(Exception):
                self._emit(
                    {
                        "type": "translation",
                        "original": original,
                        "translation": translation,
                    }
                )

    def close(self) -> None:
        return None


class NoSendSender:
    """空发送器：系统声音试译永远不会调用发弹幕接口。"""

    dry_run = True
    exit_code = 0

    def __init__(self):
        self.sent: list[str] = []

    async def enqueue(self, text: str) -> None:
        # 故意不保存也不发送，只表示消息已被“消费”。
        return None

    async def run(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    def reset(self) -> None:
        return None


class NoopNotifier:
    """系统声音试译不弹系统通知，只写日志。"""

    def notify(self, *args, **kwargs) -> None:
        return None


class TestRoomMonitor:
    """供 Pipeline 使用的假房间状态：音频源结束后按正常下播收尾。"""

    async def refresh(self) -> bool:
        return False

    async def wait_for_live(self) -> bool:
        return True

    async def wait_until_offline(self) -> None:
        await asyncio.Event().wait()


async def system_audio_pcm_source(
    stop_event: threading.Event,
    *,
    device_name: str | None = None,
    device_index: int | None = None,
    chunk_ms: int = 100,
    audio_iter_factory: Callable[..., Iterator[np.ndarray]] | None = None,
    error_sink: list[BaseException] | None = None,
) -> AsyncIterator[bytes]:
    """把阻塞式 WASAPI 采集放到后台线程，转成 asyncio 可消费的 PCM 字节流。"""
    factory = audio_iter_factory or iter_system_audio_16k
    loop = asyncio.get_running_loop()
    out_queue: asyncio.Queue = asyncio.Queue(maxsize=64)

    def _put(item) -> None:
        try:
            out_queue.put_nowait(item)
        except asyncio.QueueFull:
            with contextlib.suppress(asyncio.QueueEmpty):
                out_queue.get_nowait()
            with contextlib.suppress(asyncio.QueueFull):
                out_queue.put_nowait(item)

    def worker() -> None:
        try:
            for audio in factory(
                stop_event,
                device_name=device_name,
                device_index=device_index,
                chunk_ms=chunk_ms,
            ):
                if stop_event.is_set():
                    break
                pcm = pcm16_from_float(audio)
                if pcm:
                    loop.call_soon_threadsafe(_put, pcm)
        except Exception as exc:
            if error_sink is not None:
                error_sink.append(exc)
            stop_event.set()
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(_put, exc)
        finally:
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(_put, None)

    thread = threading.Thread(
        target=worker, name="autotl-system-audio-source", daemon=True
    )
    thread.start()
    try:
        while True:
            item = await out_queue.get()
            if item is None:
                return
            if isinstance(item, BaseException):
                raise RuntimeError(f"系统声音采集失败：{item}") from item
            yield item
    finally:
        stop_event.set()
        if thread.is_alive():
            thread.join(timeout=2)


async def run_system_audio_test(
    cfg: dict,
    *,
    base_dir: Path,
    device_name: str | None = None,
    stop_event: threading.Event | None = None,
    emit: EmitCallback | None = None,
    audio_iter_factory: Callable[..., Iterator[np.ndarray]] | None = None,
) -> int:
    """运行系统声音试译；只写日志，不登录、不连接直播间、不发送弹幕。"""
    from src.desktop_subtitle import SubtitleHost
    from src.hot_reload import HotReloader, hot_path
    from src.main import (  # 延迟导入，避免工具模块顶层副作用
        AsrService,
        Deps,
        Pipeline,
        PipelineStopped,
        start_local_model_service,
    )
    from src.translator import Translator

    stop_event = stop_event or threading.Event()
    capture_errors: list[BaseException] = []
    base = Path(base_dir)

    def _emit(payload: dict) -> None:
        if emit is not None:
            with contextlib.suppress(Exception):
                emit(payload)

    audio_cfg = cfg.get("audio") or {}
    chunk_ms = max(
        20, min(500, int(audio_cfg.get("chunk_ms", 100) or 100))
    )
    local_services = None
    asr_service = None
    subtitle_host = SubtitleHost(base)
    subtitle_task = None
    hot_reloader = HotReloader(hot_path(base), config=cfg)
    hot_reloader.prime()
    try:
        subtitle_host.start()
        subtitle_task = asyncio.create_task(subtitle_host.watch())
        _emit(
            {
                "type": "status",
                "status": "preparing",
                "message": "正在启动 ASR 与翻译服务……",
            }
        )
        local_services = await start_local_model_service(cfg)
        asr_service = AsrService(cfg)
        asr_service.start()
        translator = Translator(cfg)
        transcript = LogOnlyTranscript(emit=emit)
        sender = NoSendSender()

        async def audio_source():
            async for pcm in system_audio_pcm_source(
                stop_event,
                device_name=device_name,
                chunk_ms=chunk_ms,
                audio_iter_factory=audio_iter_factory,
                error_sink=capture_errors,
            ):
                yield pcm

        deps = Deps(
            notifier=NoopNotifier(),
            transcript=transcript,
            asr=asr_service,
            translator=translator,
            sender=sender,
            room_monitor=TestRoomMonitor(),
            audio_source=audio_source,
            sleep=asyncio.sleep,
            audio_status_path=None,
            base_dir=base,
            subtitle=subtitle_host,
        )
        pipeline = Pipeline(cfg, deps)
        hot_reloader.translator = translator
        hot_reloader.attach_pipeline(pipeline)
        deps.hot = hot_reloader
        hot_reloader.start()
        log.info(
            "%s热更新已启用，设置窗口保存后约 1 秒内生效",
            LOG_PREFIX,
        )
        _emit(
            {
                "type": "status",
                "status": "running",
                "message": "正在监听系统声音，播放声音即可开始测试（只写日志，不发弹幕）",
            }
        )
        pipeline_task = asyncio.create_task(pipeline.run())
        try:
            while not pipeline_task.done():
                if stop_event.is_set():
                    break
                await asyncio.sleep(0.2)
            if not pipeline_task.done():
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(
                        asyncio.shield(pipeline_task), timeout=5.0
                    )
            if not pipeline_task.done():
                pipeline_task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await pipeline_task
            else:
                exc = (
                    None
                    if pipeline_task.cancelled()
                    else pipeline_task.exception()
                )
                if exc is not None and not isinstance(exc, PipelineStopped):
                    raise exc
        finally:
            stop_event.set()
            if not pipeline_task.done():
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await pipeline_task
        if capture_errors:
            first = capture_errors[0]
            raise RuntimeError(f"系统声音采集失败：{first}") from first
        return 0
    finally:
        stop_event.set()
        if subtitle_task is not None:
            subtitle_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await subtitle_task
        subtitle_host.stop()
        with contextlib.suppress(Exception):
            await hot_reloader.stop()
        if asr_service is not None:
            with contextlib.suppress(Exception):
                asr_service.stop()
        if local_services is not None:
            with contextlib.suppress(Exception):
                await local_services.stop()
