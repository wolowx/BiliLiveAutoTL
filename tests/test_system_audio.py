# -*- coding: utf-8 -*-
"""系统声音采集与系统声音试译功能单元测试。"""

from __future__ import annotations

import asyncio
import queue
import threading
from types import SimpleNamespace

import numpy as np
import pytest

from src import system_audio
from src.system_audio import (
    iter_system_audio_16k,
    list_output_devices,
    system_audio_ready,
    to_16k_mono_float32,
)


def _fake_pyaudio_module():
    class FakeStream:
        def stop_stream(self):
            pass

        def close(self):
            pass

    class FakePA:
        def get_host_api_count(self):
            return 1

        def get_host_api_info_by_index(self, index):
            return {
                "name": "Windows WASAPI",
                "index": 0,
                "defaultOutputDevice": 1,
            }

        def get_device_count(self):
            return 2

        def get_device_info_by_index(self, index):
            devices = {
                0: {
                    "index": 0,
                    "name": "扬声器 (Realtek(R) Audio)",
                    "hostApi": 0,
                    "maxOutputChannels": 2,
                    "maxInputChannels": 0,
                    "defaultSampleRate": 48000,
                    "isLoopbackDevice": False,
                },
                1: {
                    "index": 1,
                    "name": "扬声器 (Realtek(R) Audio) [Loopback]",
                    "hostApi": 0,
                    "maxOutputChannels": 2,
                    "maxInputChannels": 2,
                    "defaultSampleRate": 48000,
                    "isLoopbackDevice": True,
                },
            }
            return devices[index]

        def open(self, **kwargs):
            return FakeStream()

        def get_default_wasapi_loopback(self):
            return self.get_device_info_by_index(1)

        def terminate(self):
            pass

    return SimpleNamespace(
        PyAudio=FakePA,
        paInt16=8,
        paFloat32=1,
        paContinue=0,
    )


def test_system_audio_ready_reports_missing_dependency(monkeypatch):
    def _missing():
        raise RuntimeError("缺少系统内录依赖 PyAudioWPatch")

    monkeypatch.setattr(system_audio, "_import_pyaudiowpatch", _missing)
    ready, reason = system_audio_ready()
    assert ready is False
    assert "PyAudioWPatch" in reason


def test_system_audio_ready_ok(monkeypatch):
    monkeypatch.setattr(
        system_audio, "_import_pyaudiowpatch", _fake_pyaudio_module
    )
    assert system_audio_ready() == (True, "")


def test_list_output_devices_lists_wasapi_outputs(monkeypatch):
    monkeypatch.setattr(
        system_audio, "_import_pyaudiowpatch", _fake_pyaudio_module
    )
    assert list_output_devices() == ["扬声器 (Realtek(R) Audio)"]


def test_find_loopback_device_matches_name_and_default():
    module = _fake_pyaudio_module()
    pa = module.PyAudio()
    dev = system_audio._find_loopback_device(
        pa, device_name="Realtek"
    )
    assert dev["index"] == 1
    dev_default = system_audio._find_loopback_device(pa, device_name=None)
    assert dev_default["index"] == 1


def test_iter_system_audio_uses_injected_capture_and_stops():
    class FakeCapture:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.items = [
                np.ones(1600, dtype=np.float32) * 0.1,
                None,
            ]
            self.started = False
            self.stopped = False

        def start(self):
            self.started = True

        def get_audio(self, timeout=0.2):
            if self.items:
                return self.items.pop(0)
            return None

        def stop(self):
            self.stopped = True

    created = []

    def factory(**kwargs):
        capture = FakeCapture(**kwargs)
        created.append(capture)
        return capture

    stop = threading.Event()
    gen = iter_system_audio_16k(
        stop, chunk_ms=100, capture_factory=factory
    )
    first = next(gen)
    assert first.shape == (1600,)
    assert created[0].started is True
    # 队列空时补静音帧，保证上层超时/取消可以推进
    second = next(gen)
    assert second.shape == (1600,)
    assert np.all(second == 0)
    stop.set()
    with pytest.raises(StopIteration):
        next(gen)
    assert created[0].stopped is True


def test_system_audio_pcm_source_yields_pcm_and_stops():
    ss = pytest.importorskip("src.system_audio_test")
    stop = threading.Event()

    def fake_iter(stop_event, **kwargs):
        yield np.array([0.0, 0.5, -0.5, 0.0], dtype=np.float32)
        yield np.array([0.25, 0.25], dtype=np.float32)

    async def collect():
        chunks = []
        async for pcm in ss.system_audio_pcm_source(
            stop,
            chunk_ms=100,
            audio_iter_factory=fake_iter,
        ):
            chunks.append(pcm)
        return chunks

    chunks = asyncio.run(collect())
    raw = b"".join(chunks)
    samples = np.frombuffer(raw, dtype="<i2")
    assert len(samples) == 6
    assert samples[1] == int(round(0.5 * 32767))
    assert samples[2] == int(round(-0.5 * 32767))


def test_log_only_transcript_logs_and_never_sends(caplog):
    ss = pytest.importorskip("src.system_audio_test")
    events = []
    transcript = ss.LogOnlyTranscript(emit=events.append)
    with caplog.at_level("INFO"):
        transcript.log("こんにちは", "你好", ["【你好】"])
    assert "原文：こんにちは" in caplog.text
    assert "译文：你好" in caplog.text
    assert events and events[0]["type"] == "translation"
    assert events[0]["original"] == "こんにちは"
    assert events[0]["translation"] == "你好"

    sender = ss.NoSendSender()
    assert asyncio.run(sender.enqueue("你好")) is None
    assert sender.dry_run is True


def test_pcm16_from_float_clips_values():
    ss = pytest.importorskip("src.system_audio_test")
    pcm = ss.pcm16_from_float(
        np.array([-2.0, -1.0, 0.0, 1.0, 2.0], dtype=np.float32)
    )
    samples = np.frombuffer(pcm, dtype="<i2")
    assert samples.tolist() == [-32767, -32767, 0, 32767, 32767]


def test_run_system_audio_test_uses_log_only_pipeline(monkeypatch, tmp_path):
    import src.main as main_mod
    import src.translator as translator_mod
    from src.system_audio_test import run_system_audio_test

    events = []
    stopped = {"asr": False, "local": False}

    class FakeAsr:
        def __init__(self, cfg):
            self.cfg = cfg

        def start(self):
            pass

        def stop(self):
            stopped["asr"] = True

        async def transcribe(self, pcm):
            return "こんにちは"

    class FakeTranslator:
        def __init__(self, cfg):
            self.cfg = cfg

        async def translate(self, text, context):
            return "你好"

    class FakeLocal:
        async def stop(self):
            stopped["local"] = True

    async def fake_start_local(cfg):
        return FakeLocal()

    async def fail_login(*args, **kwargs):
        raise AssertionError("系统声音试译不应登录 B 站")

    monkeypatch.setattr(main_mod, "AsrService", FakeAsr)
    monkeypatch.setattr(main_mod, "start_local_model_service", fake_start_local)
    monkeypatch.setattr(main_mod, "ensure_login", fail_login)
    monkeypatch.setattr(translator_mod, "Translator", FakeTranslator)

    cfg = {
        "room_id": 21399689,
        "dry_run": True,
        "audio": {
            "sample_rate": 16000,
            "channels": 1,
            "chunk_ms": 100,
            "gain_db": 0.0,
        },
        "vad": {
            "frame_ms": 30,
            "mode": "fixed",
            "energy_threshold": 0.02,
            "min_speech_seconds": 0.5,
            "max_speech_seconds": 5.0,
            "silence_seconds": 0.3,
            "pre_roll_ms": 100,
        },
        "danmaku": {
            "prefix": "【",
            "suffix": "】",
            "max_length": 40,
            "min_length": 2,
            "strip_period": True,
        },
        "translation": {"context_turns": 3},
        "skip_lines": {"enabled": False},
        "voice_filter": {
            "enable_vocal_separation": False,
            "feed_denoised_to_asr": False,
            "enable_voiceprint": False,
            "similarity_threshold": 0.48,
        },
        "logging": {"level": "INFO"},
    }

    def fake_audio(stop_event, **kwargs):
        speech = np.ones(1600, dtype=np.float32) * 0.2
        silence = np.zeros(1600, dtype=np.float32)
        for _ in range(12):
            yield speech
        for _ in range(6):
            yield silence

    code = asyncio.run(
        run_system_audio_test(
            cfg,
            base_dir=tmp_path,
            audio_iter_factory=fake_audio,
            emit=events.append,
        )
    )
    assert code == 0
    assert stopped == {"asr": True, "local": True}
    translations = [e for e in events if e.get("type") == "translation"]
    assert translations
    assert translations[0]["original"] == "こんにちは"
    assert translations[0]["translation"] == "你好"


def test_system_audio_test_bat_launches_console():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    text = (root / "系统声音试译.bat").read_text(encoding="utf-8")
    assert "tools\\system_audio_test.py" in text
    assert ".venv\\Scripts\\python.exe" in text


def test_run_system_audio_test_applies_hot_reload(monkeypatch, tmp_path):
    import time

    import src.main as main_mod
    import src.translator as translator_mod
    from src.hot_reload import hot_path, write_hot
    from src.system_audio_test import run_system_audio_test

    created = []

    class FakeAsr:
        def __init__(self, cfg):
            self.cfg = cfg

        def start(self):
            pass

        def stop(self):
            pass

        async def transcribe(self, pcm):
            return "こんにちは"

    class FakeTranslator:
        scheme_id = "scheme-1"
        model = "deepseek-flash"
        api_base = "https://api.deepseek.com"

        def __init__(self, cfg):
            self.cfg = cfg
            self.hot = {}
            self.system_prompt = ""
            created.append(self)

        def apply_hot(self, values):
            self.hot.update(values)

        async def translate(self, text, context):
            return "你好"

    class FakeLocal:
        async def stop(self):
            pass

    async def fake_start_local(cfg):
        return FakeLocal()

    monkeypatch.setattr(main_mod, "AsrService", FakeAsr)
    monkeypatch.setattr(main_mod, "start_local_model_service", fake_start_local)
    monkeypatch.setattr(translator_mod, "Translator", FakeTranslator)

    cfg = {
        "room_id": 21399689,
        "dry_run": True,
        "audio": {
            "sample_rate": 16000,
            "channels": 1,
            "chunk_ms": 100,
            "gain_db": 0.0,
        },
        "vad": {
            "frame_ms": 30,
            "mode": "fixed",
            "energy_threshold": 0.02,
            "min_speech_seconds": 0.5,
            "max_speech_seconds": 5.0,
            "silence_seconds": 0.3,
            "pre_roll_ms": 100,
        },
        "danmaku": {
            "prefix": "【",
            "suffix": "】",
            "max_length": 40,
            "min_length": 2,
            "strip_period": True,
        },
        "translation": {"context_turns": 3},
        "skip_lines": {"enabled": False},
        "voice_filter": {
            "enable_vocal_separation": False,
            "feed_denoised_to_asr": False,
            "enable_voiceprint": False,
            "similarity_threshold": 0.48,
        },
        "logging": {"level": "INFO"},
    }
    wrote = []

    def emit(event):
        if (
            event.get("type") == "status"
            and event.get("status") == "running"
            and not wrote
        ):
            wrote.append(True)
            write_hot(
                hot_path(tmp_path),
                {"translation": {"temperature": 0.7}},
                scheme_id="",
                room_id=21399689,
            )

    def fake_audio(stop_event, **kwargs):
        speech = np.ones(1600, dtype=np.float32) * 0.2
        silence = np.zeros(1600, dtype=np.float32)
        for _ in range(18):
            yield speech
            time.sleep(0.12)
        for _ in range(4):
            yield silence
            time.sleep(0.12)

    code = asyncio.run(
        run_system_audio_test(
            cfg,
            base_dir=tmp_path,
            audio_iter_factory=fake_audio,
            emit=emit,
        )
    )
    assert code == 0
    assert wrote
    assert created and created[0].hot.get("temperature") == 0.7


def test_system_audio_test_entry_restores_console_placement(
    monkeypatch, tmp_path
):
    import sys

    from tools import system_audio_test as entry
    from src.window_placement import SYSTEM_AUDIO_CONSOLE_KEY

    calls = []
    monkeypatch.setattr(
        entry,
        "start_console_tracker",
        lambda base_dir, **kwargs: calls.append((base_dir, kwargs)),
    )

    def fake_load_config(base_dir):
        raise entry.ConfigError("config", "stop")

    monkeypatch.setattr(entry, "load_config", fake_load_config)
    monkeypatch.setattr(
        sys,
        "argv",
        ["system_audio_test.py", "--base-dir", str(tmp_path)],
    )
    assert entry.main() == 2
    assert calls == [
        (
            tmp_path.resolve(),
            {"enabled": True, "key": SYSTEM_AUDIO_CONSOLE_KEY},
        )
    ]
