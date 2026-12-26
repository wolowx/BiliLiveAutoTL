# -*- coding: utf-8 -*-
"""本地测试模型服务（Qwen4-35B-A3B / Strata）：随机器人启动/停止。

配置只放在本机 config.json 的 ``strata`` 段，不写入公开模板。
"""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import json
import logging
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

log = logging.getLogger(__name__)


class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_ulonglong),
        ("WriteOperationCount", ctypes.c_ulonglong),
        ("OtherOperationCount", ctypes.c_ulonglong),
        ("ReadTransferCount", ctypes.c_ulonglong),
        ("WriteTransferCount", ctypes.c_ulonglong),
        ("OtherTransferCount", ctypes.c_ulonglong),
    ]


class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", ctypes.c_uint32),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", ctypes.c_uint32),
        ("SchedulingClass", ctypes.c_uint32),
    ]


class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", _IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _WindowsJob:
    """Windows 作业对象：机器人进程退出（包括被强制关闭）时自动杀掉子进程树。"""

    def __init__(self):
        self.handle = None
        self._kernel32 = None

    @classmethod
    def create(cls):
        job = cls()
        if sys.platform != "win32":
            return job
        try:
            from ctypes import wintypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateJobObjectW.argtypes = [
                ctypes.c_void_p,
                ctypes.c_wchar_p,
            ]
            kernel32.CreateJobObjectW.restype = ctypes.c_void_p
            kernel32.SetInformationJobObject.argtypes = [
                ctypes.c_void_p,
                ctypes.c_int,
                ctypes.c_void_p,
                ctypes.c_uint32,
            ]
            kernel32.SetInformationJobObject.restype = wintypes.BOOL
            kernel32.AssignProcessToJobObject.argtypes = [
                ctypes.c_void_p,
                ctypes.c_void_p,
            ]
            kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
            kernel32.OpenProcess.argtypes = [
                wintypes.DWORD,
                wintypes.BOOL,
                wintypes.DWORD,
            ]
            kernel32.OpenProcess.restype = ctypes.c_void_p
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            kernel32.CloseHandle.restype = wintypes.BOOL
            kernel32.TerminateJobObject.argtypes = [
                ctypes.c_void_p,
                wintypes.UINT,
            ]
            kernel32.TerminateJobObject.restype = wintypes.BOOL
            handle = kernel32.CreateJobObjectW(None, None)
            if not handle:
                return job
            info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            info.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
            ok = kernel32.SetInformationJobObject(
                handle, 9, ctypes.byref(info), ctypes.sizeof(info)
            )
            if not ok:
                kernel32.CloseHandle(handle)
                return job
            job.handle = handle
            job._kernel32 = kernel32
        except Exception:
            job.handle = None
            job._kernel32 = None
        return job

    def assign(self, pid: int) -> bool:
        if not self.handle or self._kernel32 is None:
            return False
        kernel32 = self._kernel32
        # PROCESS_SET_QUOTA | PROCESS_TERMINATE
        process = kernel32.OpenProcess(0x0100 | 0x0001, False, int(pid))
        if not process:
            return False
        try:
            return bool(
                kernel32.AssignProcessToJobObject(self.handle, process)
            )
        finally:
            kernel32.CloseHandle(process)

    def terminate(self) -> None:
        if self.handle and self._kernel32 is not None:
            with contextlib.suppress(Exception):
                self._kernel32.TerminateJobObject(self.handle, 1)

    def close(self) -> None:
        handle = self.handle
        self.handle = None
        if handle and self._kernel32 is not None:
            with contextlib.suppress(Exception):
                self._kernel32.CloseHandle(handle)


class StrataStartError(Exception):
    """Strata 本地服务无法启动；message 可直接写进日志/通知。"""


class StrataManager:
    def __init__(
        self,
        cfg: dict,
        probe=None,
        spawn=None,
        sleep=asyncio.sleep,
        clock=None,
    ):
        import time

        cfg = cfg if isinstance(cfg, dict) else {}
        self.enabled = bool(cfg.get("enabled", False))
        self.python = str(cfg.get("python") or "").strip()
        self.script = str(cfg.get("script") or "").strip()
        self.profile = str(cfg.get("profile") or "").strip()
        self.cwd = str(cfg.get("cwd") or "").strip()
        self.host = str(cfg.get("host") or "127.0.0.1").strip() or "127.0.0.1"
        self.port = int(cfg.get("port") or 18080)
        self.timeout = float(
            cfg.get("startup_timeout_seconds", 180) or 180
        )
        self.log_path = str(cfg.get("log_path") or "").strip()
        env = cfg.get("env") or {}
        self.extra_env = (
            {str(k): str(v) for k, v in env.items()}
            if isinstance(env, dict)
            else {}
        )
        self._probe = probe or self._default_probe
        self._spawn = spawn or self._default_spawn
        self.sleep = sleep
        self.clock = clock or time.monotonic
        self._proc = None
        self._job = None
        self._log_handle = None
        self._started = False

    @property
    def health_url(self) -> str:
        return f"http://{self.host}:{self.port}/health"

    def _default_probe_sync(self) -> bool:
        try:
            with urllib.request.urlopen(self.health_url, timeout=3) as resp:
                if not 200 <= int(resp.status) < 300:
                    return False
                data = json.loads(resp.read().decode("utf-8", "replace"))
                return data.get("status") == "ok"
        except Exception:
            return False

    async def _default_probe(self) -> bool:
        return await asyncio.to_thread(self._default_probe_sync)

    def _env(self) -> dict:
        env = os.environ.copy()
        env.update(self.extra_env)
        env.setdefault("PYTHONUTF8", "1")
        env.setdefault("PYTHONIOENCODING", "utf-8")
        return env

    async def _default_spawn(self):
        python = Path(self.python)
        script = Path(self.script)
        profile = Path(self.profile)
        if not python.is_file():
            raise StrataStartError(f"找不到 Strata Python：{python}")
        if not script.is_file():
            raise StrataStartError(f"找不到 Strata 启动脚本：{script}")
        if not profile.is_file():
            raise StrataStartError(f"找不到 Strata 运行配置：{profile}")

        cmd = [
            str(python),
            str(script),
            "serve",
            "--profile",
            str(profile),
            "--host",
            self.host,
            "--port",
            str(self.port),
        ]
        kwargs = {}
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(
                subprocess, "CREATE_NO_WINDOW", 0
            )
        handle = None
        if self.log_path:
            try:
                log_path = Path(self.log_path)
                log_path.parent.mkdir(parents=True, exist_ok=True)
                handle = open(log_path, "ab", buffering=0)
                self._log_handle = handle
            except OSError:
                handle = None
        output = handle if handle is not None else subprocess.DEVNULL
        return await asyncio.create_subprocess_exec(
            *cmd,
            cwd=self.cwd or None,
            env=self._env(),
            stdout=output,
            stderr=output,
            **kwargs,
        )

    def _attach_job(self, proc) -> None:
        if sys.platform != "win32":
            return
        job = _WindowsJob.create()
        if not job.handle:
            return
        pid = getattr(proc, "pid", None)
        if pid and job.assign(int(pid)):
            self._job = job
        else:
            job.close()
            log.warning("无法把本地测试模型加入作业对象，强制退出时可能无法自动清理")

    def _log_tail(self, limit: int = 600) -> str:
        if not self.log_path:
            return ""
        try:
            data = Path(self.log_path).read_bytes()[-limit:]
            text = data.decode("utf-8", "replace").strip()
            return f"：{text}" if text else ""
        except OSError:
            return ""

    async def _close_log(self) -> None:
        handle = self._log_handle
        self._log_handle = None
        if handle is not None:
            with contextlib.suppress(Exception):
                handle.close()

    async def ensure_running(self) -> None:
        """确保本地测试模型服务在监听；已经在跑就复用，不接管。"""
        if not self.enabled:
            return
        if await self._probe():
            log.info("本地测试模型已在运行：%s", self.health_url)
            return

        log.info(
            "正在启动本地测试模型 Qwen4：%s（%s:%s）",
            self.profile,
            self.host,
            self.port,
        )
        try:
            self._proc = await self._spawn()
        except StrataStartError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise StrataStartError(f"启动本地测试模型失败: {exc}") from exc
        self._attach_job(self._proc)

        deadline = self.clock() + self.timeout
        while self.clock() < deadline:
            proc = self._proc
            if (
                proc is not None
                and getattr(proc, "returncode", None) is not None
            ):
                tail = self._log_tail()
                await self.stop()
                raise StrataStartError(
                    f"本地测试模型启动后立即退出（code={proc.returncode}）{tail}"
                )
            if await self._probe():
                self._started = True
                log.info("本地测试模型 Qwen4 已就绪：%s", self.health_url)
                return
            await self.sleep(1.0)

        await self.stop()
        raise StrataStartError(
            f"本地测试模型启动超时（{self.timeout:.0f} 秒）：{self.health_url}"
        )

    async def stop(self) -> None:
        """只停止由本进程启动的本地测试模型；复用的外部服务不动。"""
        proc = self._proc
        self._proc = None
        self._started = False
        job = self._job
        self._job = None
        if proc is None and job is None:
            await self._close_log()
            return
        log.info("正在停止由机器人启动的本地测试模型 Qwen4")
        if job is not None:
            job.terminate()
        elif sys.platform == "win32" and proc is not None:
            pid = getattr(proc, "pid", None)
            if pid:
                with contextlib.suppress(Exception):
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(pid)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=10,
                        check=False,
                    )
        if proc is not None:
            with contextlib.suppress(Exception):
                if getattr(proc, "returncode", None) is None:
                    proc.terminate()
                await asyncio.wait_for(proc.wait(), timeout=10)
            if getattr(proc, "returncode", None) is None:
                with contextlib.suppress(Exception):
                    proc.kill()
                    await asyncio.wait_for(proc.wait(), timeout=5)
        if job is not None:
            job.close()
        await self._close_log()
