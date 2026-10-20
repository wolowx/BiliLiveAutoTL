# -*- coding: utf-8 -*-
"""主流程：等待开播 → 拉流 → VAD → ASR → 翻译 → 发弹幕。"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import AsyncIterator, Awaitable, Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.asr_client import AsrClient, AsrError, start_asr_worker  # noqa: E402
from src.config import ConfigError, load_config  # noqa: E402
from src.credential_store import LoginError  # noqa: E402
from src.danmaku_sender import (  # noqa: E402
    DanmakuSender,
    SendAuthError,
    SendTransientError,
)
from src.lock import SingleInstanceLock  # noqa: E402
from src.logging_setup import setup_logging  # noqa: E402
from src.login import ensure_login  # noqa: E402
from src.notifier import Notifier  # noqa: E402
from src.room_monitor import RoomMonitor  # noqa: E402
from src.sleep_guard import SleepGuard  # noqa: E402
from src.stream_source import (  # noqa: E402
    build_ffmpeg_cmd,
    get_audio_url,
    iter_pcm_chunks,
    resolve_ffmpeg,
)
from src.text_split import format_texts  # noqa: E402
from src.transcript_logger import TranscriptLogger  # noqa: E402
from src.translator import (  # noqa: E402
    TranslationAuthError,
    TranslationError,
    Translator,
)
from src.vad import EnergyVad  # noqa: E402
from src.watchdog import Watchdog  # noqa: E402

log = logging.getLogger("autotl.main")

DATA_DIR = ROOT / "data"


class PipelineError(Exception):
    pass


class PipelineFatalError(PipelineError):
    pass


class TranslationFatalError(PipelineError):
    pass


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

    async def run(self) -> None:
        attempts = 0
        while True:
            try:
                async for chunk in self.deps.audio_source():
                    attempts = 0
                    for utterance in self.vad.feed(chunk):
                        await self._handle(utterance)
                raise ConnectionError("直播流结束")
            except asyncio.CancelledError:
                raise
            except TranslationFatalError:
                raise
            except PipelineFatalError:
                raise
            except Exception as exc:
                attempts += 1
                if attempts > 5:
                    self.deps.notifier.notify(
                        "pipeline_error",
                        "音频中断",
                        "直播流连续 5 次重连失败，退出",
                    )
                    raise PipelineFatalError(str(exc)) from exc
                delay = 2.0 ** (attempts - 1)
                log.warning("音频中断（%d/5），%.0f 秒后重连: %s", attempts, delay, exc)
                await self.deps.sleep(delay)

    async def _handle(self, utterance) -> None:
        pcm = (utterance * 32767.0).clip(-32768, 32767).astype("<i2").tobytes()
        try:
            text = await self.deps.asr.transcribe(pcm)
        except Exception as exc:
            log.warning("ASR 失败: %s", exc)
            return
        text = (text or "").strip()
        if not text:
            return

        translated = await self._translate(text)
        if not translated:
            return

        await self.deps.sender.enqueue(translated)
        parts = format_texts(translated, **self.fmt)
        self.deps.transcript.log(text, translated, parts)

        self.context.append((text, translated))
        if self.context_turns > 0:
            self.context = self.context[-self.context_turns :]
        else:
            self.context = []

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


async def run(config: dict, deps: Deps) -> int:
    notifier = deps.notifier
    if config.get("dry_run", True):
        notifier.notify("dry_run", "试运行模式", "不会真的发弹幕")
    else:
        notifier.notify("startup", "机器人已启动", "等待开播")

    sender_task = asyncio.create_task(deps.sender.run())
    try:
        live = await deps.room_monitor.wait_for_live()
        if not live:
            log.info("等待开播超时，退出")
            return 0

        notifier.notify("live_start", "主播开播了", "开始翻译")
        offline_task = asyncio.create_task(deps.room_monitor.wait_until_offline())
        pipeline = Pipeline(config, deps)
        pipeline_task = asyncio.create_task(pipeline.run())

        done, pending = await asyncio.wait(
            {sender_task, offline_task, pipeline_task},
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)

        if pipeline_task in done:
            exc = _task_exception(pipeline_task)
            if isinstance(exc, TranslationFatalError):
                return 7
            if isinstance(exc, PipelineFatalError):
                return 5
            if exc is not None:
                log.error("管线异常: %s", exc)
                return 5

        if sender_task in done:
            exc = _task_exception(sender_task)
            if exc is not None:
                log.error("发送队列异常: %s", exc)
                return 5
            code = int(getattr(deps.sender, "exit_code", 0) or 0)
            if code:
                return code

        if offline_task in done:
            notifier.notify("live_end", "主播下播", "机器人退出")

        return int(getattr(deps.sender, "exit_code", 0) or 0)
    finally:
        with contextlib.suppress(Exception):
            await deps.sender.stop()
        try:
            await asyncio.wait_for(sender_task, timeout=2)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            sender_task.cancel()
        except Exception:
            pass


def _task_exception(task) -> BaseException | None:
    if task.cancelled():
        return None
    try:
        return task.exception()
    except Exception:
        return None


class AsrService:
    """让看门狗可以替换掉死掉的 ASR 子进程。"""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.proc = None
        self.client = None

    def start(self) -> None:
        self.proc = start_asr_worker(self.cfg)
        self.client = AsrClient("127.0.0.1", self.proc.asr_port, timeout=60)

    async def transcribe(self, pcm: bytes) -> str:
        if self.client is None:
            raise AsrError("ASR 未启动")
        return await self.client.transcribe(pcm)

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def restart(self) -> None:
        self.stop()
        self.start()

    def stop(self) -> None:
        proc = self.proc
        self.proc = None
        self.client = None
        if proc is None:
            return
        with contextlib.suppress(Exception):
            proc.terminate()
            proc.wait(timeout=5)
        if proc.poll() is None:
            with contextlib.suppress(Exception):
                proc.kill()


def _send_ok(result) -> bool:
    if not isinstance(result, dict):
        return False
    if result.get("code") == 0:
        return True
    extra = (result.get("mode_info") or {}).get("extra") or ""
    if extra:
        try:
            return json.loads(extra).get("send_from_me") is True
        except Exception:
            return False
    return False


def _classify_send_error(exc: Exception) -> Exception:
    code = getattr(exc, "code", None)
    status = getattr(exc, "status_code", None)
    text = str(exc)
    if code in (-101, -111, -403) or status in (401, 403):
        return SendAuthError(text)
    if any(key in text for key in ("登录", "csrf", "CSRF", "封禁", "禁言", "权限")):
        return SendAuthError(text)
    return SendTransientError(text)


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

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    logger = setup_logging(DATA_DIR, cfg)
    lock = SingleInstanceLock(DATA_DIR / "bot.lock")
    if not lock.acquire():
        print("[lock] 已经有一个实例在运行", flush=True)
        return 4

    notifier = Notifier(cfg)
    asr_service = None
    transcript = None
    watchdog = None
    watchdog_task = None
    sleep_guard = SleepGuard()
    try:
        cred = await ensure_login(cfg, notifier, interactive=False)
        from bilibili_api import live
        from bilibili_api.utils.danmaku import Danmaku

        room = live.LiveRoom(room_display_id=cfg["room_id"], credential=cred)

        async def get_room_info():
            return await room.get_room_info()

        room_monitor = RoomMonitor(cfg, get_room_info, notifier)

        asr_service = AsrService(cfg)
        asr_service.start()
        translator = Translator(cfg)

        async def send_danmaku(text: str) -> None:
            try:
                result = await room.send_danmaku(danmaku=Danmaku(text=text))
            except Exception as exc:
                raise _classify_send_error(exc) from exc
            if not _send_ok(result):
                raise SendTransientError("发送返回没有成功标志")

        sender = DanmakuSender(cfg, send_danmaku, notifier)
        transcript = TranscriptLogger(
            DATA_DIR,
            datetime.now().strftime("%Y%m%d_%H%M%S"),
            retention_days=int(
                (cfg.get("logging") or {}).get("transcript_retention_days", 30)
            ),
        )

        audio_cfg = cfg.get("audio") or {}
        chunk_bytes = int(
            int(audio_cfg.get("sample_rate", 16000))
            * float(audio_cfg.get("chunk_ms", 100))
            / 1000
            * 2
            * int(audio_cfg.get("channels", 1))
        )

        async def audio_source():
            url = await get_audio_url(room, cred)
            ffmpeg = resolve_ffmpeg(cfg)
            cmd = build_ffmpeg_cmd(ffmpeg, url, audio_cfg)
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            try:
                async for chunk in iter_pcm_chunks(proc, chunk_bytes):
                    yield chunk
            finally:
                if proc.returncode is None:
                    with contextlib.suppress(Exception):
                        proc.terminate()
                        await asyncio.wait_for(proc.wait(), timeout=5)
                if proc.returncode is None:
                    with contextlib.suppress(Exception):
                        proc.kill()

        deps = Deps(
            notifier=notifier,
            transcript=transcript,
            asr=asr_service,
            translator=translator,
            sender=sender,
            room_monitor=room_monitor,
            audio_source=audio_source,
            sleep=asyncio.sleep,
        )

        watchdog = Watchdog(notifier)
        watchdog.register("asr", asr_service.alive, asr_service.restart)
        watchdog_task = asyncio.create_task(watchdog.run())
        sleep_guard.start()

        return await run(cfg, deps)
    except LoginError as exc:
        logger.error("登录失败: %s", exc)
        notifier.notify("auth_error", "登录失败", str(exc))
        return 3
    except AsrError as exc:
        logger.error("ASR 启动失败: %s", exc)
        notifier.notify("pipeline_error", "ASR 启动失败", str(exc))
        return 5
    except Exception as exc:
        logger.error("主流程异常: %s", exc, exc_info=True)
        notifier.notify("pipeline_error", "主流程异常", f"{type(exc).__name__}: {exc}")
        return 5
    finally:
        sleep_guard.stop()
        if watchdog is not None:
            await watchdog.stop()
        if watchdog_task is not None:
            watchdog_task.cancel()
            with contextlib.suppress(Exception):
                await watchdog_task
        if asr_service is not None:
            asr_service.stop()
        if transcript is not None:
            transcript.close()
        lock.release()


def main() -> int:
    try:
        return asyncio.run(async_main())
    except KeyboardInterrupt:
        print("\n[exit] 已停止", flush=True)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
