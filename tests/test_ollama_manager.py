# -*- coding: utf-8 -*-
import pytest

from src.ollama_manager import OllamaManager, OllamaStartError


def make_cfg(timeout=5):
    return {
        "translation": {
            "api_base": "http://127.0.0.1:11434/v1",
            "ollama_exe": r"E:\Ollama\ollama.exe",
            "ollama_models_dir": r"E:\LocalMT\models",
            "ollama_start_timeout_seconds": timeout,
            "ollama_keep_alive": "5m",
        }
    }


class FakeProc:
    def __init__(self):
        self.returncode = None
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


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    async def sleep(self, seconds):
        self.t += seconds


def test_auto_detects_ollama_when_path_blank(monkeypatch, tmp_path):
    exe = tmp_path / "ollama.exe"
    exe.write_bytes(b"")
    monkeypatch.setattr(
        "src.ollama_setup.find_ollama", lambda cfg: str(exe)
    )
    monkeypatch.setattr(
        "src.ollama_manager.LEGACY_MODELS_DIR", tmp_path / "missing"
    )
    manager = OllamaManager({"translation": {}})
    assert manager.exe == str(exe)
    assert manager.models_dir.endswith("data\\ollama\\models")


def test_uses_legacy_models_dir_when_default_missing(monkeypatch, tmp_path):
    exe = tmp_path / "ollama.exe"
    exe.write_bytes(b"")
    legacy = tmp_path / "legacy-models"
    legacy.mkdir()
    monkeypatch.setattr("src.ollama_manager.LEGACY_MODELS_DIR", legacy)
    manager = OllamaManager(
        {"translation": {"ollama_exe": str(exe)}}
    )
    assert manager.models_dir == str(legacy)


async def test_reuses_running_ollama():
    calls = {"spawn": 0}

    async def probe():
        return True

    async def spawn():
        calls["spawn"] += 1
        return FakeProc()

    manager = OllamaManager(make_cfg(), probe=probe, spawn=spawn)
    await manager.ensure_running()
    assert calls["spawn"] == 0
    await manager.stop()


async def test_starts_and_stops_owned_process():
    states = iter([False, False, True])
    proc = FakeProc()

    async def probe():
        return next(states)

    async def spawn():
        return proc

    clock = FakeClock()
    manager = OllamaManager(
        make_cfg(),
        probe=probe,
        spawn=spawn,
        sleep=clock.sleep,
        clock=clock,
    )
    await manager.ensure_running()
    assert manager._started is True
    await manager.stop()
    assert proc.terminated is True


async def test_start_timeout_terminates_process():
    proc = FakeProc()

    async def probe():
        return False

    async def spawn():
        return proc

    clock = FakeClock()
    manager = OllamaManager(
        make_cfg(timeout=3),
        probe=probe,
        spawn=spawn,
        sleep=clock.sleep,
        clock=clock,
    )
    with pytest.raises(OllamaStartError, match="超时"):
        await manager.ensure_running()
    assert proc.terminated is True


async def test_stop_does_not_touch_external_server():
    proc = FakeProc()

    async def probe():
        return True

    async def spawn():
        return proc

    manager = OllamaManager(make_cfg(), probe=probe, spawn=spawn)
    await manager.ensure_running()
    await manager.stop()
    assert proc.terminated is False


def test_env_points_models_to_configured_dir():
    manager = OllamaManager(make_cfg())
    env = manager._env()
    assert env["OLLAMA_MODELS"] == r"E:\LocalMT\models"
    assert env["OLLAMA_KEEP_ALIVE"] == "5m"
