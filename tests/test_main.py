# -*- coding: utf-8 -*-
import asyncio
import json
import logging
import time
from types import SimpleNamespace

import numpy as np

from src.main import (
    AsrService,
    Deps,
    Pipeline,
    PipelineStopped,
    _ensure_asr_ready,
    _live_end_message,
    request_system_shutdown,
    resolve_base_dir,
    run,
    run_forever,
    running_state_values,
    start_local_model_service,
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


class FakeSubtitle:
    def __init__(self):
        self.pushed = []

    def push(self, original, translation):
        self.pushed.append((original, translation))
        return True


class FakeASR:
    async def transcribe(self, pcm):
        return "テスト"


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
        self.reset_calls = 0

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

    def reset(self):
        self.reset_calls += 1
        self.stopped = False
        self._stop.clear()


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
        self.wait_not_live_calls = 0

    async def wait_for_live(self):
        return self.live

    async def wait_until_not_live(self, timeout_seconds=None):
        self.wait_not_live_calls += 1
        return True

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
    asr=None,
    room_monitor=None,
    sleeps=None,
    audio_status_path=None,
    start_services=None,
    base_dir=None,
    subtitle=None,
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
        base_dir=base_dir,
        subtitle=subtitle,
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


async def test_run_forever_waits_again_after_live_when_enabled(monkeypatch):
    deps = make_deps(audio_factory=lambda: None)
    calls = []

    async def fake_run(config, deps):
        calls.append(1)
        deps.session_live_seen = len(calls) <= 2
        return 0

    monkeypatch.setattr("src.main.run", fake_run)
    code = await run_forever(
        {"keep_waiting": True, "max_wait_for_live_seconds": 120}, deps
    )
    assert code == 0
    assert len(calls) == 3
    assert deps.sender.reset_calls == 2


async def test_run_forever_uses_hot_keep_waiting(monkeypatch):
    deps = make_deps(audio_factory=lambda: None)
    deps.hot = SimpleNamespace(keep_waiting=True, max_wait_seconds=120)
    calls = []

    async def fake_run(config, deps):
        calls.append(1)
        deps.session_live_seen = len(calls) <= 2
        return 0

    monkeypatch.setattr("src.main.run", fake_run)
    code = await run_forever({"keep_waiting": False}, deps)
    assert code == 0
    assert len(calls) == 3


async def test_run_forever_exits_when_disabled(monkeypatch):
    deps = make_deps(audio_factory=lambda: None)
    calls = []

    async def fake_run(config, deps):
        calls.append(1)
        deps.session_live_seen = True
        return 0

    monkeypatch.setattr("src.main.run", fake_run)
    code = await run_forever({"keep_waiting": False}, deps)
    assert code == 0
    assert len(calls) == 1


async def test_run_forever_does_not_retry_fatal_exit(monkeypatch):
    deps = make_deps(audio_factory=lambda: None)
    calls = []

    async def fake_run(config, deps):
        calls.append(1)
        deps.session_live_seen = True
        return 5

    monkeypatch.setattr("src.main.run", fake_run)
    code = await run_forever({"keep_waiting": True}, deps)
    assert code == 5
    assert len(calls) == 1


async def test_keep_waiting_audio_exhaustion_ends_session_cleanly():
    def broken_audio():
        async def gen():
            raise RuntimeError("ffmpeg died")
            yield b""

        return gen()

    deps = make_deps(
        audio_factory=broken_audio,
        room_monitor=FakeRoomMonitor(live=True, refresh_live=True),
    )
    cfg = make_cfg()
    cfg["keep_waiting"] = True
    code = await run(cfg, deps)
    assert code == 0
    assert deps.audio_session_end is True


async def test_run_forever_waits_for_offline_after_audio_exhaustion(
    monkeypatch,
):
    deps = make_deps(audio_factory=lambda: None)
    calls = []

    async def fake_run(config, deps):
        calls.append(1)
        if len(calls) == 1:
            deps.session_live_seen = True
            deps.audio_session_end = True
            return 0
        deps.session_live_seen = False
        return 0

    monkeypatch.setattr("src.main.run", fake_run)
    code = await run_forever({"keep_waiting": True}, deps)
    assert code == 0
    assert len(calls) == 2
    assert deps.room_monitor.wait_not_live_calls == 1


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


async def test_local_model_service_skips_deepseek(monkeypatch):
    events = []

    class FakeManager:
        def __init__(self, cfg):
            events.append("init")

        async def ensure_running(self):
            events.append("ensure")

    monkeypatch.setattr("src.main.OllamaManager", FakeManager)
    cfg = {"translation": {"model_profile": "deepseek"}}
    assert await start_local_model_service(cfg) is None
    assert events == []


class RawPeriodTranslator(FakeTranslator):
    async def translate(self, text, context):
        self.calls += 1
        self.last_raw_translation = "测试。"
        return "测试"


async def test_pipeline_pushes_raw_period_to_subtitle_but_stripped_to_sender():
    subtitle = FakeSubtitle()
    deps = make_deps(
        audio_factory=lambda: None,
        translator=RawPeriodTranslator(result="测试"),
        subtitle=subtitle,
    )
    pipeline = Pipeline(make_cfg(), deps)

    await pipeline._handle(np.zeros(1600, dtype=np.float32))

    assert subtitle.pushed == [("テスト", "测试。")]
    assert deps.sender.enqueued == ["测试"]


async def test_pipeline_pushes_desktop_subtitle_for_accepted_translation():
    subtitle = FakeSubtitle()
    deps = make_deps(
        audio_factory=lambda: None,
        translator=FakeTranslator(result="测试"),
        subtitle=subtitle,
    )
    pipeline = Pipeline(make_cfg(), deps)

    await pipeline._handle(np.zeros(1600, dtype=np.float32))

    assert subtitle.pushed == [("テスト", "测试。")]
    assert deps.sender.enqueued == ["测试"]


async def test_pipeline_does_not_push_subtitle_for_blocked_translation():
    subtitle = FakeSubtitle()
    deps = make_deps(
        audio_factory=lambda: None,
        translator=FakeTranslator(result="喂" * 100),
        subtitle=subtitle,
    )
    pipeline = Pipeline(make_cfg(), deps)

    await pipeline._handle(np.zeros(1600, dtype=np.float32))

    assert subtitle.pushed == []
    assert deps.sender.enqueued == []


class _PunctuationASR:
    async def transcribe(self, pcm):
        return "。"


async def test_punctuation_only_asr_is_not_translated():
    translator = FakeTranslator()
    deps = make_deps(
        audio_factory=lambda: None,
        translator=translator,
        asr=_PunctuationASR(),
    )
    pipeline = Pipeline(make_cfg(), deps)
    await pipeline._handle(np.zeros(1600, dtype=np.float32))
    assert translator.calls == 0
    assert deps.sender.enqueued == []
    assert deps.transcript.logs == []


async def test_model_meta_translation_is_not_sent():
    translator = FakeTranslator(result="（无内容）")
    deps = make_deps(audio_factory=lambda: None, translator=translator)
    pipeline = Pipeline(make_cfg(), deps)
    await pipeline._handle(np.zeros(1600, dtype=np.float32))
    assert translator.calls == 1
    assert deps.sender.enqueued == []
    assert deps.transcript.logs == []


class SequenceTranslator:
    def __init__(self, results):
        self.results = list(results)
        self.calls = 0

    async def translate(self, text, context):
        result = self.results[min(self.calls, len(self.results) - 1)]
        self.calls += 1
        return result


REPEATED = "莉多酱一安静下来就不知道该怎么办了，用这招吧！"


async def test_repeat_guard_allows_two_then_blocks_third(caplog):
    translator = FakeTranslator(result=REPEATED)
    deps = make_deps(audio_factory=lambda: None, translator=translator)
    pipeline = Pipeline(make_cfg(), deps)

    with caplog.at_level(logging.WARNING):
        for _ in range(5):
            await pipeline._handle(np.zeros(1600, dtype=np.float32))

    assert deps.sender.enqueued == [REPEATED, REPEATED]
    assert len(deps.transcript.logs) == 2
    assert pipeline.context == []
    events = [args[0] for args, _ in deps.notifier.calls]
    assert "repeat_translation" in events
    assert "拦截重复译文" in caplog.text


async def test_repeat_guard_ignores_short_translations():
    translator = FakeTranslator(result="啊！")
    deps = make_deps(audio_factory=lambda: None, translator=translator)
    pipeline = Pipeline(make_cfg(), deps)

    for _ in range(5):
        await pipeline._handle(np.zeros(1600, dtype=np.float32))

    assert deps.sender.enqueued == ["啊！"] * 5


async def test_repeat_guard_resets_after_different_translation():
    other = "另一句完全不同的长译文"
    translator = SequenceTranslator(
        [REPEATED, REPEATED, other, REPEATED, REPEATED, REPEATED]
    )
    deps = make_deps(audio_factory=lambda: None, translator=translator)
    pipeline = Pipeline(make_cfg(), deps)

    for _ in range(6):
        await pipeline._handle(np.zeros(1600, dtype=np.float32))

    assert deps.sender.enqueued == [REPEATED, REPEATED, other, REPEATED, REPEATED]
    assert pipeline.context == [("テスト", other)]


async def test_repeat_guard_removes_poisoned_context():
    translator = FakeTranslator(result=REPEATED)
    deps = make_deps(audio_factory=lambda: None, translator=translator)
    pipeline = Pipeline(make_cfg(), deps)

    for _ in range(3):
        await pipeline._handle(np.zeros(1600, dtype=np.float32))

    assert deps.sender.enqueued == [REPEATED, REPEATED]
    assert pipeline.context == []


async def test_repeat_guard_can_be_disabled():
    cfg = make_cfg()
    cfg["danmaku"]["repeat_guard_enabled"] = False
    translator = FakeTranslator(result=REPEATED)
    deps = make_deps(audio_factory=lambda: None, translator=translator)
    pipeline = Pipeline(cfg, deps)

    for _ in range(4):
        await pipeline._handle(np.zeros(1600, dtype=np.float32))

    assert deps.sender.enqueued == [REPEATED] * 4


async def test_local_model_service_starts_qwen_strata(monkeypatch):
    events = []

    class FakeStrata:
        def __init__(self, cfg):
            events.append(("init", cfg))

        async def ensure_running(self):
            events.append("ensure")

    import src.strata_manager as strata_mod

    monkeypatch.setattr(strata_mod, "StrataManager", FakeStrata)
    cfg = {
        "translation": {
            "scheme_id": "qwen4-local",
            "api_base": "http://127.0.0.1:18080/v1",
        },
        "strata": {"enabled": True, "port": 18080},
    }
    manager = await start_local_model_service(cfg)
    assert isinstance(manager, FakeStrata)
    assert events[0][0] == "init"
    assert events[1] == "ensure"


async def test_local_model_service_skips_qwen_when_other_scheme(monkeypatch):
    events = []

    class FakeStrata:
        def __init__(self, cfg):
            events.append("init")

        async def ensure_running(self):
            events.append("ensure")

    import src.strata_manager as strata_mod

    monkeypatch.setattr(strata_mod, "StrataManager", FakeStrata)
    cfg = {
        "translation": {
            "scheme_id": "deepseek",
            "api_base": "https://api.deepseek.com",
        },
        "strata": {"enabled": True, "port": 18080},
    }
    manager = await start_local_model_service(cfg)
    assert manager is None
    assert events == []


async def test_local_model_service_starts_ollama_scheme(monkeypatch):
    events = []

    class FakeManager:
        def __init__(self, cfg):
            events.append("init")

        async def ensure_running(self):
            events.append("ensure")

    monkeypatch.setattr("src.main.OllamaManager", FakeManager)
    cfg = {"translation": {"scheme_type": "ollama"}}
    manager = await start_local_model_service(cfg)
    assert isinstance(manager, FakeManager)
    assert events == ["init", "ensure"]


async def test_local_model_service_skips_openai_scheme(monkeypatch):
    events = []

    class FakeManager:
        def __init__(self, cfg):
            events.append("init")

        async def ensure_running(self):
            events.append("ensure")

    monkeypatch.setattr("src.main.OllamaManager", FakeManager)
    cfg = {"translation": {"scheme_type": "openai"}}
    assert await start_local_model_service(cfg) is None
    assert events == []


def test_pipeline_apply_hot_danmaku_updates_format_and_guard():
    deps = make_deps(audio_factory=lambda: None)
    pipeline = Pipeline(make_cfg(), deps)
    pipeline.apply_hot_danmaku(
        {
            "prefix": "[",
            "suffix": "]",
            "max_length": 20,
            "min_length": 1,
            "strip_period": False,
            "repeat_guard_enabled": False,
            "repeat_guard_min_length": 8,
            "repeat_guard_max_consecutive": 1,
            "repeat_guard_reset_after": 5,
        }
    )
    assert pipeline.fmt["prefix"] == "["
    assert pipeline.fmt["suffix"] == "]"
    assert pipeline.fmt["max_length"] == 20
    assert pipeline.fmt["min_length"] == 1
    assert pipeline.fmt["strip_period"] is False
    assert pipeline.repeat_guard_enabled is False
    assert pipeline.repeat_guard_min_length == 8
    assert pipeline.repeat_guard_max_consecutive == 1
    assert pipeline.repeat_guard_reset_after == 5


async def test_pipeline_skips_repeated_line_before_translator(
    tmp_path, caplog
):
    texts = ["1回じゃ終わらないよ"] * 3

    class SequenceASR:
        def __init__(self):
            self.index = 0

        async def transcribe(self, pcm):
            value = texts[self.index]
            self.index += 1
            return value

    translator = FakeTranslator(result="测试")
    deps = make_deps(
        audio_factory=lambda: None,
        translator=translator,
        asr=SequenceASR(),
        base_dir=tmp_path,
    )
    cfg = make_cfg()
    cfg["room_id"] = 123456
    cfg["skip_lines"] = {
        "enabled": True,
        "auto_detect": True,
        "repeat_threshold": 3,
        "min_length": 6,
        "similarity_threshold": 0.9,
        "log_skipped": True,
    }
    pipeline = Pipeline(cfg, deps)
    with caplog.at_level(logging.INFO, logger="autotl.main"):
        for _ in range(3):
            await pipeline._handle(np.zeros(1600, dtype=np.float32))

    assert translator.calls == 2
    assert deps.sender.enqueued == ["测试", "测试"]
    assert len(deps.transcript.logs) == 2
    assert "跳过翻译[自动重复]" in caplog.text
    assert "原文：1回じゃ終わらないよ" in caplog.text
    assert "译文：测试" in caplog.text


async def test_pipeline_manual_skip_logs_history_translation(
    tmp_path, caplog
):
    transcripts = tmp_path / "data" / "transcripts"
    transcripts.mkdir(parents=True)
    (transcripts / "live_20261220_120000.txt").write_text(
        "[12:00:00] 原文：電行石火じゃ\n"
        "          译文：电光石火啦\n\n",
        encoding="utf-8",
    )
    (tmp_path / "123456不翻译台词.txt").write_text(
        "含:石火\n", encoding="utf-8"
    )

    class StaticASR:
        async def transcribe(self, pcm):
            return "電行石火じゃ"

    translator = FakeTranslator(result="不该调用")
    deps = make_deps(
        audio_factory=lambda: None,
        translator=translator,
        asr=StaticASR(),
        base_dir=tmp_path,
    )
    cfg = make_cfg()
    cfg["room_id"] = 123456
    cfg["skip_lines"] = {"enabled": True, "min_length": 6}
    pipeline = Pipeline(cfg, deps)
    with caplog.at_level(logging.INFO, logger="autotl.main"):
        await pipeline._handle(np.zeros(1600, dtype=np.float32))

    assert translator.calls == 0
    assert deps.sender.enqueued == []
    assert "跳过翻译[手动清单]" in caplog.text
    assert "原文：電行石火じゃ" in caplog.text
    assert "译文：电光石火啦" in caplog.text


def test_pipeline_apply_hot_skip_lines_updates_filter():
    deps = make_deps(audio_factory=lambda: None)
    pipeline = Pipeline(make_cfg(), deps)
    pipeline.apply_hot_skip_lines(
        {
            "enabled": False,
            "auto_detect": False,
            "repeat_threshold": 4,
            "min_length": 5,
            "similarity_threshold": 0.85,
            "log_skipped": False,
            "session_only": True,
        }
    )
    assert pipeline.skip_filter.enabled is False
    assert pipeline.skip_filter.auto_detect is True
    assert pipeline.skip_filter.repeat_threshold == 4
    assert pipeline.skip_filter.min_length == 5
    assert pipeline.skip_filter.similarity_threshold == 0.85
    assert pipeline.skip_filter.log_skipped is True
    assert pipeline.skip_filter.session_only is True
    assert pipeline.config["skip_lines"]["repeat_threshold"] == 4


async def test_pipeline_drops_translation_split_into_four_or_more_parts(caplog):
    four_parts = ("あ" * 30 + "。") * 4
    translator = FakeTranslator(result=four_parts)
    deps = make_deps(audio_factory=lambda: None, translator=translator)
    pipeline = Pipeline(make_cfg(), deps)

    with caplog.at_level(logging.WARNING):
        await pipeline._handle(np.zeros(1600, dtype=np.float32))

    assert deps.sender.enqueued == []
    assert deps.transcript.logs == []
    assert "拦截异常长译文" in caplog.text
    events = [args[0] for args, _ in deps.notifier.calls]
    assert "repeat_translation" in events


async def test_pipeline_drops_runaway_translation_even_within_three_parts(caplog):
    # 38 + 38 + 24 = 3 段，分段数没超限，但内容本身是 100 个「喂」
    translator = FakeTranslator(result="喂" * 100)
    deps = make_deps(audio_factory=lambda: None, translator=translator)
    pipeline = Pipeline(make_cfg(), deps)

    with caplog.at_level(logging.WARNING):
        await pipeline._handle(np.zeros(1600, dtype=np.float32))

    assert deps.sender.enqueued == []
    assert deps.transcript.logs == []
    assert "异常复读译文" in caplog.text


async def test_pipeline_keeps_legitimate_three_part_translation():
    text = (
        "我其实更想看的是那些山峦，但是实在太困了……"
        "虽然可以休息一会儿，不过结婚还是不行呢。"
        "不过，请一定要好好休息，每晚都要充分休息哦"
    )
    translator = FakeTranslator(result=text)
    deps = make_deps(audio_factory=lambda: None, translator=translator)
    pipeline = Pipeline(make_cfg(), deps)

    await pipeline._handle(np.zeros(1600, dtype=np.float32))

    assert deps.sender.enqueued == [text]
    assert len(deps.transcript.logs) == 1
    assert len(deps.transcript.logs[0][2]) == 3


async def test_runaway_translation_clears_context_immediately():
    translator = SequenceTranslator([REPEATED, "喂" * 100])
    deps = make_deps(audio_factory=lambda: None, translator=translator)
    pipeline = Pipeline(make_cfg(), deps)

    await pipeline._handle(np.zeros(1600, dtype=np.float32))
    assert pipeline.context == [( "テスト", REPEATED)]

    await pipeline._handle(np.zeros(1600, dtype=np.float32))
    assert deps.sender.enqueued == [REPEATED]
    assert pipeline.context == []


async def test_too_many_parts_clears_context_immediately():
    four_parts = ("あ" * 30 + "。") * 4
    translator = SequenceTranslator([REPEATED, four_parts])
    deps = make_deps(audio_factory=lambda: None, translator=translator)
    pipeline = Pipeline(make_cfg(), deps)

    await pipeline._handle(np.zeros(1600, dtype=np.float32))
    assert pipeline.context == [("テスト", REPEATED)]

    await pipeline._handle(np.zeros(1600, dtype=np.float32))
    assert deps.sender.enqueued == [REPEATED]
    assert pipeline.context == []


async def test_abnormal_translation_resets_repeat_guard_state():
    translator = SequenceTranslator(
        [REPEATED, REPEATED, "喂" * 100, REPEATED]
    )
    deps = make_deps(audio_factory=lambda: None, translator=translator)
    pipeline = Pipeline(make_cfg(), deps)

    for _ in range(4):
        await pipeline._handle(np.zeros(1600, dtype=np.float32))

    # 异常后计数重置，第三次 REPEATED 按第一次重新算，不触发整句拦截
    assert deps.sender.enqueued == [REPEATED, REPEATED, REPEATED]
    assert pipeline.context == [("テスト", REPEATED)]


def test_resolve_base_dir_defaults_to_code_dir(tmp_path):
    assert resolve_base_dir(tmp_path, {}) == tmp_path


def test_resolve_base_dir_uses_absolute_override(tmp_path):
    code = tmp_path / "code"
    base = tmp_path / "preview"
    assert resolve_base_dir(code, {"AUTOTL_BASE_DIR": str(base)}) == (
        base.resolve()
    )


def test_resolve_base_dir_resolves_relative_override(tmp_path):
    code = tmp_path / "code"
    assert resolve_base_dir(
        code, {"AUTOTL_BASE_DIR": "preview"}
    ) == (code / "preview").resolve()


def test_live_end_message_mentions_shutdown():
    assert _live_end_message({"shutdown_after_live": True}) == "机器人退出并关机"
    assert _live_end_message({"keep_waiting": True}) == "机器人继续等待下次开播"
    assert (
        _live_end_message(
            {"keep_waiting": False},
            SimpleNamespace(keep_waiting=False, shutdown_after_live=True),
        )
        == "机器人退出并关机"
    )


def test_request_system_shutdown_command():
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return SimpleNamespace(returncode=0)

    assert request_system_shutdown(30, runner=fake_run) is True
    cmd, kwargs = calls[0]
    assert cmd[:4] == ["shutdown", "/s", "/t", "30"]
    assert kwargs["check"] is False
    assert kwargs["capture_output"] is True


def test_request_system_shutdown_reports_failure():
    def fake_run(cmd, **kwargs):
        return SimpleNamespace(returncode=1)

    assert request_system_shutdown(30, runner=fake_run) is False


def test_stop_confirmed_offline_marks_flag():
    deps = make_deps(audio_factory=lambda: None)
    pipeline = Pipeline(make_cfg(), deps)
    queue = asyncio.Queue()
    pipeline._stop_confirmed_offline(queue)
    assert deps.offline_confirmed is True
    assert isinstance(queue.get_nowait(), PipelineStopped)


async def test_run_marks_offline_confirmed_on_normal_offline():
    offline = asyncio.Event()
    deps = make_deps(
        audio_factory=once_then_wait(b""),
        room_monitor=FakeRoomMonitor(live=True, offline_event=offline),
    )
    task = asyncio.create_task(run(make_cfg(), deps))
    await asyncio.sleep(0)
    offline.set()
    code = await asyncio.wait_for(task, timeout=2)
    assert code == 0
    assert deps.offline_confirmed is True


async def test_run_forever_requests_shutdown_after_offline(monkeypatch):
    deps = make_deps(audio_factory=lambda: None)

    async def fake_run(config, deps):
        deps.session_live_seen = True
        deps.offline_confirmed = True
        return 0

    monkeypatch.setattr("src.main.run", fake_run)
    code = await run_forever(
        {"keep_waiting": False, "shutdown_after_live": True}, deps
    )
    assert code == 0
    assert deps.shutdown_requested is True


async def test_run_forever_uses_hot_shutdown_after_live(monkeypatch):
    deps = make_deps(audio_factory=lambda: None)
    deps.hot = SimpleNamespace(
        keep_waiting=False, shutdown_after_live=True, max_wait_seconds=120
    )

    async def fake_run(config, deps):
        deps.session_live_seen = True
        deps.offline_confirmed = True
        return 0

    monkeypatch.setattr("src.main.run", fake_run)
    code = await run_forever(
        {"keep_waiting": True, "shutdown_after_live": False}, deps
    )
    assert code == 0
    assert deps.shutdown_requested is True


async def test_run_forever_does_not_shutdown_without_confirmed_live_end(
    monkeypatch,
):
    deps = make_deps(audio_factory=lambda: None)

    async def fake_run(config, deps):
        deps.session_live_seen = True
        deps.offline_confirmed = False
        return 0

    monkeypatch.setattr("src.main.run", fake_run)
    code = await run_forever({"shutdown_after_live": True}, deps)
    assert code == 0
    assert deps.shutdown_requested is False


async def test_run_forever_does_not_shutdown_when_never_live(monkeypatch):
    deps = make_deps(audio_factory=lambda: None)

    async def fake_run(config, deps):
        deps.session_live_seen = False
        deps.offline_confirmed = True
        return 0

    monkeypatch.setattr("src.main.run", fake_run)
    code = await run_forever({"shutdown_after_live": True}, deps)
    assert code == 0
    assert deps.shutdown_requested is False


def test_running_state_values_includes_shutdown_after_live():
    values = running_state_values(
        {"room_id": 1, "keep_waiting": False, "shutdown_after_live": True}
    )
    assert values["shutdown_after_live"] is True


async def test_shutdown_audio_exhaustion_ends_session_cleanly():
    def broken_audio():
        async def gen():
            raise RuntimeError("ffmpeg died")
            yield b""

        return gen()

    deps = make_deps(
        audio_factory=broken_audio,
        room_monitor=FakeRoomMonitor(live=True, refresh_live=True),
    )
    cfg = make_cfg()
    cfg["keep_waiting"] = False
    cfg["shutdown_after_live"] = True
    code = await run(cfg, deps)
    assert code == 0
    assert deps.audio_session_end is True
    assert deps.offline_confirmed is True


async def test_shutdown_audio_exhaustion_uses_hot_values():
    def broken_audio():
        async def gen():
            raise RuntimeError("ffmpeg died")
            yield b""

        return gen()

    deps = make_deps(
        audio_factory=broken_audio,
        room_monitor=FakeRoomMonitor(live=True, refresh_live=True),
    )
    deps.hot = SimpleNamespace(
        keep_waiting=False,
        shutdown_after_live=True,
        max_wait_seconds=120,
        attach_pipeline=lambda _pipeline: None,
    )
    cfg = make_cfg()
    cfg["keep_waiting"] = False
    cfg["shutdown_after_live"] = False
    code = await run(cfg, deps)
    assert code == 0
    assert deps.offline_confirmed is True


def test_pipeline_apply_hot_voice_filter_updates_filter_and_config():
    deps = make_deps(audio_factory=lambda: None)
    pipeline = Pipeline(make_cfg(), deps)
    received = {}
    pipeline.voice_filter = SimpleNamespace(
        apply_hot=lambda values: received.update(values)
    )
    pipeline.apply_hot_voice_filter(
        {
            "enable_vocal_separation": True,
            "feed_denoised_to_asr": True,
            "enable_voiceprint": True,
            "similarity_threshold": 0.55,
        }
    )
    assert received["enable_voiceprint"] is True
    assert pipeline.config["voice_filter"]["enable_vocal_separation"] is True
    assert pipeline.config["voice_filter"]["similarity_threshold"] == 0.55


def test_running_state_values_includes_voice_filter():
    values = running_state_values(
        {
            "room_id": 1,
            "voice_filter": {
                "enable_vocal_separation": True,
                "feed_denoised_to_asr": False,
                "enable_voiceprint": True,
                "similarity_threshold": 0.52,
            },
        }
    )
    assert values["voice_filter"] == {
        "enable_vocal_separation": True,
        "feed_denoised_to_asr": False,
        "enable_voiceprint": True,
        "similarity_threshold": 0.52,
    }


async def test_pipeline_handle_skips_voiceprint_rejected_utterance():
    deps = make_deps(audio_factory=lambda: None)
    pipeline = Pipeline(make_cfg(), deps)
    calls = []

    async def fake_transcribe(pcm):
        calls.append(pcm)
        return "テスト"

    deps.asr.transcribe = fake_transcribe

    async def reject(_utterance):
        return False

    pipeline.voice_filter = SimpleNamespace(
        verify_utterance_async=reject
    )
    await pipeline._handle(np.zeros(1600, dtype=np.float32))
    assert calls == []
