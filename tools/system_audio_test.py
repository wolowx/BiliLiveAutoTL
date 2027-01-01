# -*- coding: utf-8 -*-
"""系统声音试译独立进程入口：捕捉系统播放声音，只写日志，不发弹幕。"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import signal
import sys
import threading
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parents[1]
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from src.config import ConfigError, load_config  # noqa: E402
from src.lock import SingleInstanceLock  # noqa: E402
from src.logging_setup import setup_logging  # noqa: E402
from src.system_audio import system_audio_ready  # noqa: E402
from src.system_audio_test import (  # noqa: E402
    LOG_PREFIX,
    run_system_audio_test,
)
from src.window_placement import (  # noqa: E402
    SYSTEM_AUDIO_CONSOLE_KEY,
    start_console_tracker,
)


def _resolve_base_dir(code_dir: Path) -> Path:
    raw = str(os.environ.get("AUTOTL_BASE_DIR") or "").strip()
    if not raw:
        return Path(code_dir)
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = Path(code_dir) / path
    return path.resolve()


def _emit_json(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False), flush=True)


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    parser = argparse.ArgumentParser(
        description="捕捉系统声音进行翻译测试（只写日志，不发送弹幕）"
    )
    parser.add_argument("--base-dir", type=str, default="")
    parser.add_argument("--device", type=str, default="")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    base_dir = (
        Path(args.base_dir).resolve()
        if args.base_dir
        else _resolve_base_dir(CODE_DIR)
    )
    start_console_tracker(
        base_dir, enabled=True, key=SYSTEM_AUDIO_CONSOLE_KEY
    )

    def emit(payload: dict) -> None:
        if args.json:
            _emit_json(payload)

    try:
        cfg = load_config(base_dir)
    except ConfigError as exc:
        print(f"[config] {exc}", flush=True)
        emit({"type": "result", "ok": False, "error": str(exc)})
        return 2

    data_dir = base_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    logger = setup_logging(data_dir, cfg, console=not args.json)
    logger.info(
        "%s启动系统声音试译（只打印日志，不登录直播间、不发送弹幕）",
        LOG_PREFIX,
    )
    logger.info(
        "%s输出设备：%s",
        LOG_PREFIX,
        args.device or "系统默认输出（自动跟随）",
    )
    logger.info(
        "%s请播放电脑上的直播录播、切片或网页声音，按 Ctrl+C 停止试译",
        LOG_PREFIX,
    )
    ready, reason = system_audio_ready()
    if not ready:
        logger.error("%s%s", LOG_PREFIX, reason)
        emit({"type": "result", "ok": False, "error": reason})
        return 1

    stop_event = threading.Event()

    def _handle_signal(_signum, _frame):
        stop_event.set()

    for sig in (
        getattr(signal, "SIGINT", None),
        getattr(signal, "SIGTERM", None),
    ):
        if sig is not None:
            with contextlib.suppress(Exception):
                signal.signal(sig, _handle_signal)

    emit(
        {
            "type": "status",
            "status": "starting",
            "message": "正在准备系统声音试译……",
        }
    )
    lock = SingleInstanceLock(data_dir / "system_audio_test.lock")
    if not lock.acquire():
        message = "系统声音试译已经在运行"
        logger.warning("%s%s", LOG_PREFIX, message)
        emit({"type": "result", "ok": False, "error": message})
        return 4
    try:
        try:
            code = asyncio.run(
                run_system_audio_test(
                    cfg,
                    base_dir=base_dir,
                    device_name=args.device or None,
                    stop_event=stop_event,
                    emit=emit if args.json else None,
                )
            )
        except KeyboardInterrupt:
            stop_event.set()
            code = 0
        except Exception as exc:
            logger.error("%s系统声音试译失败：%s", LOG_PREFIX, exc)
            emit({"type": "result", "ok": False, "error": str(exc)})
            return 1
    finally:
        lock.release()
    logger.info("%s系统声音试译已结束", LOG_PREFIX)
    emit(
        {
            "type": "result",
            "ok": code == 0,
            "stopped": stop_event.is_set(),
            **({"error": "试译异常结束"} if code != 0 else {}),
        }
    )
    return int(code)


if __name__ == "__main__":
    raise SystemExit(main())
