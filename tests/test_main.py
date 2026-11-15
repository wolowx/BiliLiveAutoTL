# -*- coding: utf-8 -*-
import asyncio
import json
import time

import numpy as np

from src.main import (
    AsrService,
    Deps,
    Pipeline,
    _ensure_asr_ready,
    run,
)
from src.room_monitor import RoomMonitorError
from src.translator import TranslationAuthError, TranslationError

SR = 16000


def tone(seconds, amp=0.1):
    n = int(SR * seconds)
    t = np.arange(n) / SR
    return (np.sin(2 * np.pi * 440 * t) * amp * 32767).astype("<i2").tobytes()


def silence(seconds):
    return np.zeros(int(SR * seconds), dtype="<i2").tobytes()


def make_cfg(dry_run=True):
    return {
        "dry_run": dry_run,
        "vad": {
            "frame_ms": 30,
            "energy_threshold": 0.05,
            "min_speech_seconds": 1.5,
            "max_speech_seconds": 5.0,
            "silence_seconds": 0.3,
            "pre_roll_ms": 200,
        },
        "danmaku": {
            "prefix": "【",
            "suffix": "】",
            "max_length": 40,
            "min_length": 2,
            "strip_period": True,
        },
        "translation": {"context_turns": 3},
        "logging": {"transcript_retention_days": 30},
    }


class FakeNotifier:
    def __init__(self):
        self.calls = []

    def notify(self, *args, **kwargs):
        self.calls.append((args, kwargs))


class FakeTranscript:
    def __init__(self):
        self.logs = []

    def log(self, original, translation, sent):
        self.logs.append((original, translation, sent))


class FakeASR:
    def __init__(self, text="テスト"):
        self.text = text

    async def transcribe(self, pcm):
        return self.text


class FakeTranslator:
    def __init__(self, result="测试", error=None):
        self.result = result
        self.error = error
        self.calls = 0

    async def translate(self, text, context):
        self.calls += 1
        if self.error:
            raise self.error
        return self.result


class FakeSender:
    def __init__(self, exit_code=0, immediate=False):
        self.exit_code = exit_code
        self.immediate = immediate
        self.enqueued = []
        self.done = asyncio.Event()
        self._stop = asyncio.Event()
        self.stopped = False

    async def run(self):
        if self.immediate:
            return
        await self._stop.wait()

    async def stop(self):
        self.stopped = True
        self._stop.set()

    async def enqueue(self, text):
        self.enqueued.append(text)
        self.done.set()


class FakeRoomMonitor:
    def __init__(
        self,
        live=True,
        offline_event=None,
        refresh_live=None,
        offline_error=None,
        on_refresh=None,
    ):
        self.live = live
        self.offline_event = offline_event
        self.refresh_live = refresh_live
        self.offline_error = offline_error
        self.on_refresh = on_refresh
        self.refresh_calls = 0

    async def wait_for_live(self):
        return self.live

    async def wait_until_offline(self):
        if self.offline_error is not None:
            raise self.offline_error
        if self.offline_event is not None:
            await self.offline_event.wait()
        else:
            await asyncio.Event().wait()

    async def refresh(self):
        self.refresh_calls += 1
        if self.on_refresh is not None:
            self.on_refresh()
        return self.refresh_live


def make_deps(
    *,
    audio_factory,
    sender=None,
    translator=None,
    room_monitor=None,
    sleeps=None,
    audio_status_path=None,
    start_services=None,
    asr=None,
):
    sleeps = sleeps if sleeps is not None else []

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        await asyncio.sleep(0)

    return Deps(
        notifier=FakeNotifier(),
        transcript=FakeTranscript(),
        asr=asr or FakeASR(),
        translator=translator or FakeTranslator(),
        sender=sender or FakeSender(),
        room_monitor=room_monitor or FakeRoomMonitor(),
        audio_source=audio_factory,
        sleep=fake_sleep,
        audio_status_path=audio_status_path,
        start_services=start_services,
    )


def once_then_wait(pcm):
    async def gen():
        yield pcm
        await asyncio.Event().wait()

    return gen


async def test_pipeline_writes_audio_status(tmp_path):
    cfg = make_cfg()
    cfg["room_id"] = 21399689
    path = tmp_path / "audio_status.json"
    deps = make_deps(
        audio_factory=lambda: None,
        audio_status_path=path,
    )
    pipeline = Pipeline(cfg, deps)
    pipeline.vad.feed(tone(1.0) + silence(1.0))
    pipeline._last_status_write = 0.0
    pipeline._write_status_if_due()
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["ok"] is True
    assert data["room_id"] == 21399689
    assert data["percentiles_dbfs"]["90"] > data["percentiles_dbfs"]["20"]
    assert "recommended_gain_db" in data
    assert data["current"]["gain_db"] == 0.0


async def test_chinese_utterance_is_skipped_before_translation():
    deps = make_deps(
        audio_factory=lambda: None,
        asr=FakeASR("在昔年道上的朋友，如今死的死伤的伤，毫不狼狈。"),
        translator=FakeTranslator(result="不应该调用"),
    )
    pipeline = Pipeline(make_cfg(), deps)
    await pipeline._handle(np.zeros(1600, dtype=np.float32))
    assert deps.translator.calls == 0
    assert deps.sender.enqueued == []


async def test_mixed_chinese_utterance_is_skipped():
    deps = make_deps(
        audio_factory=lambda: None,
        asr=FakeASR("これ偶去了什么晋级幻术师巨落，至今下落不明。"),
        translator=FakeTranslator(result="不应该调用"),
    )
    pipeline = Pipeline(make_cfg(), deps)
    await pipeline._handle(np.zeros(1600, dtype=np.float32))
    assert deps.translator.calls == 0
    assert deps.sender.enqueued == []


async def test_punctuation_only_utterance_is_skipped():
    deps = make_deps(
        audio_factory=lambda: None,
        asr=FakeASR("。"),
        translator=FakeTranslator(result="（无需翻译）"),
    )
    pipeline = Pipeline(make_cfg(), deps)
    await pipeline._handle(np.zeros(1600, dtype=np.float32))
    assert deps.translator.calls == 0
    assert deps.sender.enqueued == []


async def test_meta_translation_is_not_sent():
    deps = make_deps(
        audio_factory=lambda: None,
        translator=FakeTranslator(result="这是中文，跳过"),
    )
    pipeline = Pipeline(make_cfg(), deps)
    await pipeline._handle(np.zeros(1600, dtype=np.float32))
    assert deps.translator.calls == 1
    assert deps.sender.enqueued == []


async def test_any_translation_with_chinese_word_is_not_sent():
    deps = make_deps(
        audio_factory=lambda: None,
        translator=FakeTranslator(result="有中文版吗？"),
    )
    pipeline = Pipeline(make_cfg(), deps)
    await pipeline._handle(np.zeros(1600, dtype=np.float32))
    assert deps.translator.calls == 1
    assert deps.sender.enqueued == []


async def test_plain_chinese_note_is_not_sent():
    deps = make_deps(
        audio_factory=lambda: None,
        translator=FakeTranslator(result="这句是中文"),
    )
    pipeline = Pipeline(make_cfg(), deps)
    await pipeline._handle(np.zeros(1600, dtype=np.float32))
    assert deps.translator.calls == 1
    assert deps.sender.enqueued == []


async def test_bracketed_meta_translation_is_not_sent():
    deps = make_deps(
        audio_factory=lambda: None,
        translator=FakeTranslator(result="（无需翻译）"),
    )
    pipeline = Pipeline(make_cfg(), deps)
    await pipeline._handle(np.zeros(1600, dtype=np.float32))
    assert deps.translator.calls == 1
    assert deps.sender.enqueued == []


async def test_dry_run_processes_one_utterance_and_exits():
    pcm = tone(2.0) + silence(0.4)
    sender = FakeSender()
    deps = make_deps(
        audio_factory=once_then_wait(pcm),
        sender=sender,
        room_monitor=FakeRoomMonitor(live=True, offline_event=sender.done),
    )
    code = await run(make_cfg(dry_run=True), deps)
    assert code == 0
    assert sender.enqueued == ["测试"]
    assert deps.transcript.logs == [("テスト", "测试", ["【测试】"])]
    assert any(call[0][0] == "live_start" for call in deps.notifier.calls)


async def test_not_live_exits_after_max_wait():
    sender = FakeSender()
    deps = make_deps(
        audio_factory=once_then_wait(b""),
        sender=sender,
        room_monitor=FakeRoomMonitor(live=False),
    )
    code = await run(make_cfg(), deps)
    assert code == 0
    assert sender.stopped is True


async def test_services_not_started_while_waiting_for_live():
    calls = []

    async def start_services():
        calls.append("start")

    deps = make_deps(
        audio_factory=once_then_wait(b""),
        room_monitor=FakeRoomMonitor(live=False),
        start_services=start_services,
    )
    code = await run(make_cfg(), deps)
    assert code == 0
    assert calls == []


async def test_services_start_after_live():
    calls = []

    async def start_services():
        calls.append("start")

    pcm = tone(2.0) + silence(0.4)
    sender = FakeSender()
    deps = make_deps(
        audio_factory=once_then_wait(pcm),
        sender=sender,
        room_monitor=FakeRoomMonitor(
            live=True, offline_event=sender.done
        ),
        start_services=start_services,
    )
    code = await run(make_cfg(dry_run=True), deps)
    assert code == 0
    assert calls == ["start"]
    assert sender.enqueued == ["测试"]


async def test_offline_after_grace_exits():
    offline = asyncio.Event()
    offline.set()
    sender = FakeSender()

    async def never_audio():
        await asyncio.Event().wait()
        yield b""

    deps = make_deps(
        audio_factory=lambda: never_audio(),
        sender=sender,
        room_monitor=FakeRoomMonitor(live=True, offline_event=offline),
    )
    code = await run(make_cfg(), deps)
    assert code == 0


async def test_auth_error_returns_3():
    sender = FakeSender(exit_code=3, immediate=True)
    deps = make_deps(
        audio_factory=once_then_wait(b""),
        sender=sender,
        room_monitor=FakeRoomMonitor(live=True),
    )
    code = await run(make_cfg(), deps)
    assert code == 3


async def test_translation_auth_error_returns_7():
    pcm = tone(2.0) + silence(0.4)
    deps = make_deps(
        audio_factory=once_then_wait(pcm),
        translator=FakeTranslator(error=TranslationAuthError("auth")),
        room_monitor=FakeRoomMonitor(live=True),
    )
    code = await run(make_cfg(), deps)
    assert code == 7


async def test_repeated_translation_failures_return_7():
    pcm = (tone(2.0) + silence(0.4)) * 15
    sleeps = []
    deps = make_deps(
        audio_factory=once_then_wait(pcm),
        translator=FakeTranslator(error=TranslationError("boom")),
        room_monitor=FakeRoomMonitor(live=True),
        sleeps=sleeps,
    )
    code = await run(make_cfg(), deps)
    assert code == 7
    assert deps.translator.calls >= 30
    assert 60 in sleeps


async def test_ffmpeg_reconnect_gives_up_after_8():
    calls = {"n": 0}
    sleeps = []

    def broken_audio():
        calls["n"] += 1

        async def gen():
            raise RuntimeError("ffmpeg died")
            yield b""

        return gen()

    deps = make_deps(
        audio_factory=broken_audio,
        room_monitor=FakeRoomMonitor(live=True),
        sleeps=sleeps,
    )
    code = await run(make_cfg(), deps)
    assert code == 5
    assert calls["n"] == 9
    assert [1.0, 2.0, 4.0, 8.0, 16.0, 32.0, 64.0, 128.0] == sleeps[:8]


async def test_reconnect_budget_confirms_offline_and_stops_cleanly():
    calls = {"n": 0}

    def broken_audio():
        async def gen():
            raise RuntimeError("ffmpeg died")
            yield b""

        return gen()

    monitor = FakeRoomMonitor(live=True, refresh_live=True)

    def flip_offline():
        calls["n"] += 1
        if calls["n"] >= 10:
            monitor.refresh_live = False

    monitor.on_refresh = flip_offline
    deps = make_deps(
        audio_factory=broken_audio,
        room_monitor=monitor,
    )
    code = await run(make_cfg(), deps)
    assert code == 0
    assert monitor.refresh_calls == 10
    assert any(call[0][0] == "live_end" for call in deps.notifier.calls)


async def ended_audio():
    return
    yield b""


async def never_audio():
    await asyncio.Event().wait()
    yield b""


async def test_stream_end_when_room_offline_exits_cleanly():
    offline = asyncio.Event()
    offline.set()
    monitor = FakeRoomMonitor(
        live=True, offline_event=offline, refresh_live=False
    )
    deps = make_deps(audio_factory=lambda: ended_audio(), room_monitor=monitor)
    code = await run(make_cfg(), deps)
    assert code == 0
    assert monitor.refresh_calls >= 1
    assert any(call[0][0] == "live_end" for call in deps.notifier.calls)


async def test_short_chunk_does_not_reset_reconnect_budget():
    calls = {"n": 0}
    sleeps = []

    def flaky_audio():
        calls["n"] += 1

        async def gen():
            yield tone(0.1)
            raise RuntimeError("ffmpeg died")

        return gen()

    deps = make_deps(
        audio_factory=flaky_audio,
        room_monitor=FakeRoomMonitor(live=True, refresh_live=True),
        sleeps=sleeps,
    )
    code = await run(make_cfg(), deps)
    assert code == 5
    assert calls["n"] == 9
    assert [1.0, 2.0, 4.0, 8.0, 16.0, 32.0, 64.0, 128.0] == sleeps[:8]


async def test_audio_stall_triggers_reconnect():
    calls = {"n": 0}

    def stalled_audio():
        calls["n"] += 1

        async def gen():
            await asyncio.Event().wait()
            yield b""

        return gen()

    cfg = make_cfg()
    cfg["audio"] = {"stall_seconds": 0.02}
    deps = make_deps(
        audio_factory=stalled_audio,
        room_monitor=FakeRoomMonitor(live=True, refresh_live=True),
    )
    code = await run(cfg, deps)
    assert code == 5
    assert calls["n"] == 9


async def test_offline_monitor_error_returns_5():
    monitor = FakeRoomMonitor(
        live=True,
        refresh_live=False,
        offline_error=RoomMonitorError("api down"),
    )
    deps = make_deps(audio_factory=lambda: ended_audio(), room_monitor=monitor)
    code = await run(make_cfg(), deps)
    assert code == 5
    assert any(call[0][0] == "pipeline_error" for call in deps.notifier.calls)


async def test_stream_end_exits_when_sender_stops_during_grace():
    sender = FakeSender(exit_code=6)
    monitor = FakeRoomMonitor(
        live=True,
        offline_event=asyncio.Event(),
        refresh_live=False,
        on_refresh=sender._stop.set,
    )
    deps = make_deps(
        audio_factory=lambda: ended_audio(), sender=sender, room_monitor=monitor
    )
    code = await asyncio.wait_for(run(make_cfg(), deps), timeout=2)
    assert code == 6


class _FakeAsr:
    def __init__(self, alive=True):
        self._alive = alive
        self.started = 0
        self.restarted = 0

    def alive(self):
        return self._alive

    def start(self):
        self.started += 1

    async def restart(self):
        self.restarted += 1


async def test_ensure_asr_ready_reuses_healthy_preloaded_model():
    asr = _FakeAsr(alive=True)
    await _ensure_asr_ready(asr, preloaded=True)
    assert asr.started == 0
    assert asr.restarted == 0


async def test_ensure_asr_ready_restarts_dead_preloaded_model():
    asr = _FakeAsr(alive=False)
    await _ensure_asr_ready(asr, preloaded=True)
    assert asr.started == 0
    assert asr.restarted == 1


async def test_ensure_asr_ready_starts_when_not_preloaded():
    asr = _FakeAsr(alive=False)
    await _ensure_asr_ready(asr, preloaded=False)
    assert asr.started == 1
    assert asr.restarted == 0


async def test_asr_stop_kills_process_tree(monkeypatch):
    import src.main as main_mod

    calls = []

    class FakeProc:
        pid = 4321

        def poll(self):
            return None

        def terminate(self):
            calls.append("terminate")

        def kill(self):
            calls.append("kill")

        def wait(self, timeout=None):
            calls.append(("wait", timeout))
            return 0

    def fake_run(args, **kwargs):
        calls.append(list(args))

    monkeypatch.setattr(main_mod.os, "name", "nt")
    monkeypatch.setattr(main_mod.subprocess, "run", fake_run)

    svc = AsrService({})
    svc.proc = FakeProc()
    svc._stop_process()

    assert svc.proc is None
    assert calls[0][:5] == ["taskkill", "/F", "/T", "/PID", "4321"]
    assert "terminate" in calls
    assert "kill" in calls


async def test_asr_restart_is_serialized(monkeypatch):
    svc = AsrService({})
    events = []

    def stop():
        events.append("stop-start")
        time.sleep(0.01)
        events.append("stop-end")

    def start():
        events.append("start-start")
        time.sleep(0.01)
        events.append("start-end")

    monkeypatch.setattr(svc, "_stop_process", stop)
    monkeypatch.setattr(svc, "_start_process", start)

    await asyncio.gather(svc.restart(), svc.restart())
    svc.stop()

    cycle = ["stop-start", "stop-end", "start-start", "start-end"]
    assert events[:8] == cycle * 2


async def test_watchdog_fatal_event_returns_5():
    fatal = asyncio.Event()
    fatal.set()
    deps = make_deps(
        audio_factory=lambda: never_audio(),
        room_monitor=FakeRoomMonitor(live=True),
    )
    deps.fatal_event = fatal
    code = await run(make_cfg(), deps)
    assert code == 5
