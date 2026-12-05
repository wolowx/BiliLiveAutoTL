# -*- coding: utf-8 -*-
"""本地翻译模型：按需启动/停止 Ollama（仅本地 Ollama 方案使用）。"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[1]
LEGACY_MODELS_DIR = Path(r"E:\LocalMT\models")


class OllamaStartError(Exception):
    """Ollama 无法启动；message 可直接写进日志/通知。"""


class OllamaManager:
    def __init__(
        self,
        cfg: dict,
        probe=None,
        spawn=None,
        sleep=asyncio.sleep,
        clock=time.monotonic,
    ):
        translation = (cfg or {}).get("translation", {})
        exe = str(translation.get("ollama_exe") or "").strip()
        if not exe:
            try:
                from src.ollama_setup import find_ollama

                exe = find_ollama(cfg) or ""
            except Exception:
                exe = ""
        self.exe = exe
        models_dir = str(translation.get("ollama_models_dir") or "").strip()
        if not models_dir:
            default_dir = ROOT / "data" / "ollama" / "models"
            if default_dir.exists() or not LEGACY_MODELS_DIR.exists():
                models_dir = str(default_dir)
            else:
                models_dir = str(LEGACY_MODELS_DIR)
        self.models_dir = models_dir
        self.keep_alive = str(
            translation.get("ollama_keep_alive") or "5m"
        )
        self.timeout = float(
            translation.get("ollama_start_timeout_seconds", 30) or 30
        )
        parsed = urlparse(
            str(
                translation.get("api_base")
                or "http://127.0.0.1:11434/v1"
            )
        )
        self.host = parsed.hostname or "127.0.0.1"
        self.port = int(parsed.port or 11434)
        self._probe = probe or self._default_probe
        self._spawn = spawn or self._default_spawn
        self.sleep = sleep
        self.clock = clock
        self._proc = None
        self._started = False

    @property
    def version_url(self) -> str:
        return f"http://{self.host}:{self.port}/api/version"

    def _default_probe_sync(self) -> bool:
        try:
            with urllib.request.urlopen(self.version_url, timeout=1) as resp:
                return 200 <= int(resp.status) < 300
        except Exception:
            return False

    async def _default_probe(self) -> bool:
        return await asyncio.to_thread(self._default_probe_sync)

    def _env(self) -> dict:
        env = os.environ.copy()
        env["OLLAMA_MODELS"] = self.models_dir
        env["OLLAMA_KEEP_ALIVE"] = self.keep_alive
        env.setdefault("OLLAMA_NUM_PARALLEL", "1")
        return env

    async def _default_spawn(self):
        exe = Path(self.exe)
        if not exe.exists():
            raise OllamaStartError(f"找不到 Ollama：{exe}")
        kwargs = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        return await asyncio.create_subprocess_exec(
            str(exe),
            "serve",
            env=self._env(),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
            **kwargs,
        )

    async def ensure_running(self) -> None:
        """确保 Ollama 在监听；已经在跑就复用，不接管。"""
        if await self._probe():
            log.info("Ollama 已在运行：%s", self.version_url)
            return

        log.info("正在启动 Ollama：%s（模型目录 %s）", self.exe, self.models_dir)
        try:
            self._proc = await self._spawn()
        except OllamaStartError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise OllamaStartError(f"启动 Ollama 失败: {exc}") from exc

        deadline = self.clock() + self.timeout
        while self.clock() < deadline:
            proc = self._proc
            if proc is not None and getattr(proc, "returncode", None) is not None:
                raise OllamaStartError(
                    f"Ollama 启动后立即退出（code={proc.returncode}）"
                )
            if await self._probe():
                self._started = True
                log.info("Ollama 已就绪：%s", self.version_url)
                return
            await self.sleep(0.5)

        await self.stop()
        raise OllamaStartError(
            f"Ollama 启动超时（{self.timeout:.0f} 秒）：{self.version_url}"
        )

    async def stop(self) -> None:
        """只停止由本进程启动的 Ollama；复用的外部服务不动。"""
        proc = self._proc
        self._proc = None
        self._started = False
        if proc is None:
            return
        log.info("正在停止由机器人启动的 Ollama")
        with contextlib.suppress(Exception):
            proc.terminate()
            await asyncio.wait_for(proc.wait(), timeout=10)
        if getattr(proc, "returncode", None) is None:
            with contextlib.suppress(Exception):
                proc.kill()
                await asyncio.wait_for(proc.wait(), timeout=5)
