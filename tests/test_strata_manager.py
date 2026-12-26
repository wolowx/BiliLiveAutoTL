# -*- coding: utf-8 -*-
import asyncio
import subprocess
import sys
import time

import pytest

from src.strata_manager import StrataManager, StrataStartError


class FakeProc:
    def __init__(self, pid=None, returncode=None):
        self.pid = pid
        self.returncode = returncode
        self.terminated = False
        self.killed = False

    def terminate(self):
        self.terminated = True
        self.returncode = -15

    def kill(self):
        self.killed = True
        self.returncode = -9

    async def wait(self):
        return self.returncode


def _cfg(timeout=5):
    return {
        "enabled": True,
        "host": "127.0.0.1",
        "port": 18080,
        "startup_timeout_seconds": timeout,
    }


async def test_reuses_running_service_without_spawning():
    calls = {"spawn": 0}

    async def probe():
        return True

    async def spawn():
        calls["spawn"] += 1
        return FakeProc()

    manager = StrataManager(_cfg(), probe=probe, spawn=spawn)
    await manager.ensure_running()
    assert calls["spawn"] == 0
    await manager.stop()


async def test_starts_and_stops_owned_process():
    states = iter([False, True])
    proc = FakeProc()

    async def probe():
        return next(states)

    async def spawn():
        return proc

    manager = StrataManager(_cfg(), probe=probe, spawn=spawn)
    await manager.ensure_running()
    assert manager._started is True
    await manager.stop()
    assert proc.terminated is True


async def test_start_timeout_stops_process():
    proc = FakeProc()

    async def probe():
        return False

    async def spawn():
        return proc

    class Clock:
        def __init__(self):
            self.t = 0.0

        def __call__(self):
            return self.t

        async def sleep(self, seconds):
            self.t += seconds

    clock = Clock()
    manager = StrataManager(
        _cfg(timeout=3),
        probe=probe,
        spawn=spawn,
        sleep=clock.sleep,
        clock=clock,
    )
    with pytest.raises(StrataStartError, match="超时"):
        await manager.ensure_running()
    assert proc.terminated is True


async def test_immediate_exit_raises_with_code():
    proc = FakeProc(returncode=1)

    async def probe():
        return False

    async def spawn():
        return proc

    manager = StrataManager(_cfg(), probe=probe, spawn=spawn)
    with pytest.raises(StrataStartError, match="立即退出"):
        await manager.ensure_running()


def _pid_alive(pid: int) -> bool:
    output = subprocess.run(
        ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    return str(pid) in output


def _write_parent_script(path):
    path.write_text(
        "import subprocess, sys, time\n"
        "from pathlib import Path\n"
        "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "Path(sys.argv[1]).write_text(str(p.pid), encoding='utf-8')\n"
        "time.sleep(60)\n",
        encoding="utf-8",
    )


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Object")
async def test_stop_kills_child_process_tree(tmp_path):
    child_pid_file = tmp_path / "child.pid"
    parent = tmp_path / "parent.py"
    _write_parent_script(parent)
    states = iter([False, False, True])

    async def probe():
        return next(states, True)

    async def spawn():
        return await asyncio.create_subprocess_exec(
            sys.executable,
            str(parent),
            str(child_pid_file),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )

    manager = StrataManager(
        _cfg(timeout=15), probe=probe, spawn=spawn, sleep=asyncio.sleep
    )
    await manager.ensure_running()
    try:
        deadline = time.monotonic() + 10
        while not child_pid_file.exists() and time.monotonic() < deadline:
            await asyncio.sleep(0.1)
        assert child_pid_file.exists()
        child_pid = int(child_pid_file.read_text(encoding="utf-8"))
        assert _pid_alive(child_pid)
        assert manager._job is not None
        await manager.stop()
        await asyncio.sleep(0.5)
        assert not _pid_alive(child_pid)
    finally:
        await manager.stop()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows Job Object")
async def test_job_close_kills_child_when_parent_dies(tmp_path):
    child_pid_file = tmp_path / "child.pid"
    parent = tmp_path / "parent.py"
    _write_parent_script(parent)
    states = iter([False, False, True])

    async def probe():
        return next(states, True)

    async def spawn():
        return await asyncio.create_subprocess_exec(
            sys.executable,
            str(parent),
            str(child_pid_file),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )

    manager = StrataManager(
        _cfg(timeout=15), probe=probe, spawn=spawn, sleep=asyncio.sleep
    )
    await manager.ensure_running()
    try:
        deadline = time.monotonic() + 10
        while not child_pid_file.exists() and time.monotonic() < deadline:
            await asyncio.sleep(0.1)
        assert child_pid_file.exists()
        child_pid = int(child_pid_file.read_text(encoding="utf-8"))
        assert _pid_alive(child_pid)
        job = manager._job
        assert job is not None
        manager._job = None
        job.close()  # 模拟机器人被强制退出时句柄自动关闭
        deadline = time.monotonic() + 5
        while _pid_alive(child_pid) and time.monotonic() < deadline:
            await asyncio.sleep(0.1)
        assert not _pid_alive(child_pid)
    finally:
        await manager.stop()
