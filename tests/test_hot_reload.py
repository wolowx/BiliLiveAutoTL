# -*- coding: utf-8 -*-
import logging

from src.hot_reload import HotReloader, read_hot, write_hot


class FakeSender:
    def __init__(self):
        self.values = {}
        self.dry_run = True

    def apply_hot(self, values):
        self.values.update(values)
        if "dry_run" in values:
            self.dry_run = bool(values["dry_run"])


class FakeTranslator:
    def __init__(self, scheme_id="scheme-1"):
        self.scheme_id = scheme_id
        self.values = {}
        self.system_prompt = ""

    def apply_hot(self, values):
        self.values.update(values)


class FakeRoomMonitor:
    def __init__(self):
        self.values = {}

    def apply_hot(self, values):
        self.values.update(values)


class FakeVad:
    def __init__(self):
        self.values = {}

    def apply_hot(self, values):
        self.values.update(values)


class FakePipeline:
    def __init__(self):
        self.context_turns = 3
        self.vad = FakeVad()
        self.danmaku = {}
        self.skip_lines = {}

    def apply_hot_danmaku(self, values):
        self.danmaku.update(values)

    def apply_hot_skip_lines(self, values):
        self.skip_lines.update(values)


def make_reloader(tmp_path):
    sender = FakeSender()
    translator = FakeTranslator()
    room = FakeRoomMonitor()
    pipeline = FakePipeline()
    reloader = HotReloader(
        tmp_path / "data" / "热更新.json",
        sender=sender,
        translator=translator,
        room_monitor=room,
        config={"room_id": 1, "keep_waiting": False},
    )
    reloader.attach_pipeline(pipeline)
    return reloader, sender, translator, room, pipeline


def test_write_and_read_hot(tmp_path):
    path = tmp_path / "热更新.json"
    write_hot(path, {"dry_run": False}, scheme_id="s1", room_id=2, seq=7)
    data = read_hot(path)
    assert data["seq"] == 7
    assert data["room_id"] == 2
    assert data["scheme_id"] == "s1"
    assert data["values"] == {"dry_run": False}


def test_poll_applies_hot_values(tmp_path):
    reloader, sender, translator, room, pipeline = make_reloader(tmp_path)
    write_hot(
        reloader.path,
        {
            "dry_run": False,
            "keep_waiting": True,
            "poll_interval_seconds": 12,
            "max_wait_for_live_seconds": 600,
            "danmaku": {"prefix": "["},
            "vad": {"mode": "fixed"},
            "translation": {"temperature": 0.8, "context_turns": 5},
        },
        scheme_id="scheme-1",
        room_id=1,
    )

    assert reloader.poll() is True
    assert sender.dry_run is False
    assert sender.values["prefix"] == "["
    assert room.values["poll_interval_seconds"] == 12
    assert pipeline.context_turns == 5
    assert pipeline.vad.values["mode"] == "fixed"
    assert pipeline.danmaku["prefix"] == "["
    assert translator.values["temperature"] == 0.8
    assert reloader.keep_waiting is True
    assert reloader.max_wait_seconds == 600


def test_poll_skips_translation_for_other_scheme(tmp_path):
    reloader, _, translator, _, _ = make_reloader(tmp_path)
    write_hot(
        reloader.path,
        {"translation": {"temperature": 0.8}},
        scheme_id="scheme-1",
        room_id=1,
        seq=1,
    )
    reloader.poll()
    assert translator.values["temperature"] == 0.8

    write_hot(
        reloader.path,
        {"translation": {"temperature": 1.6}},
        scheme_id="scheme-2",
        room_id=1,
        seq=2,
    )
    assert reloader.poll() is True
    assert translator.values["temperature"] == 0.8


def test_prompt_and_glossary_apply_only_for_same_room(tmp_path):
    reloader, _, translator, _, _ = make_reloader(tmp_path)
    write_hot(
        reloader.path,
        {"translation": {"prompt": "{source_lang}提示", "glossary": "a b"}},
        scheme_id="scheme-1",
        room_id=1,
    )
    reloader.poll()
    assert "日语提示" in translator.system_prompt
    assert "a => b" in translator.system_prompt

    write_hot(
        reloader.path,
        {"translation": {"prompt": "新提示", "glossary": "c d"}},
        scheme_id="scheme-1",
        room_id=2,
        seq=999,
    )
    reloader.poll()
    assert translator.system_prompt == "新提示"


def test_poll_applies_skip_lines(tmp_path, caplog):
    reloader, _, _, _, pipeline = make_reloader(tmp_path)
    write_hot(
        reloader.path,
        {
            "skip_lines": {
                "repeat_threshold": 4,
                "min_length": 5,
                "similarity_threshold": 0.85,
            }
        },
        scheme_id="scheme-1",
        room_id=1,
    )
    with caplog.at_level(logging.INFO, logger="autotl.hot_reload"):
        assert reloader.poll() is True
    assert pipeline.skip_lines["repeat_threshold"] == 4
    assert pipeline.skip_lines["min_length"] == 5
    assert pipeline.skip_lines["similarity_threshold"] == 0.85
    assert "重复台词阈值=4" in caplog.text
    assert "跳过最短字数=5" in caplog.text


def test_logs_specific_applied_parameters(caplog, tmp_path):
    reloader, _, _, _, _ = make_reloader(tmp_path)
    write_hot(
        reloader.path,
        {
            "dry_run": False,
            "danmaku": {"prefix": "["},
            "vad": {"mode": "fixed"},
            "translation": {"temperature": 0.8},
        },
        scheme_id="scheme-1",
        room_id=1,
    )
    with caplog.at_level(logging.INFO, logger="autotl.hot_reload"):
        reloader.poll()
    assert "试运行=关" in caplog.text
    assert "前缀='['" in caplog.text
    assert "VAD 模式='fixed'" in caplog.text
    assert "温度=0.8" in caplog.text


def test_invalid_hot_file_is_ignored(tmp_path):
    path = tmp_path / "热更新.json"
    path.write_text("{bad json", encoding="utf-8")
    reloader, sender, _, _, _ = make_reloader(tmp_path)
    assert reloader.prime() is False
    assert sender.dry_run is True


def test_prime_does_not_apply_old_file(tmp_path):
    reloader, sender, _, _, _ = make_reloader(tmp_path)
    write_hot(
        reloader.path,
        {"dry_run": False},
        scheme_id="scheme-1",
        room_id=1,
        seq=10,
    )
    assert reloader.prime() is True
    assert sender.dry_run is True

    write_hot(
        reloader.path,
        {"dry_run": False},
        scheme_id="scheme-1",
        room_id=1,
        seq=11,
    )
    assert reloader.poll() is True
    assert sender.dry_run is False


def test_applied_hot_values_update_running_state(tmp_path):
    reloader, _, _, _, _ = make_reloader(tmp_path)
    write_hot(
        reloader.path,
        {
            "dry_run": False,
            "danmaku": {"prefix": "["},
            "vad": {"mode": "fixed"},
            "translation": {
                "temperature": 0.8,
                "prompt": "新提示",
                "glossary": "a b",
            },
        },
        scheme_id="scheme-1",
        room_id=1,
    )
    reloader.poll()

    from src.running_state import read_running_state

    values = read_running_state(tmp_path)["values"]
    assert values["dry_run"] is False
    assert values["danmaku"]["prefix"] == "["
    assert values["vad"]["mode"] == "fixed"
    assert values["translation"]["temperature"] == 0.8
    assert values["prompt"] == "新提示"
    assert values["glossary"] == "a b"


def test_skipped_translation_is_not_written_to_running_state(tmp_path):
    reloader, _, _, _, _ = make_reloader(tmp_path)
    write_hot(
        reloader.path,
        {"translation": {"temperature": 0.8, "prompt": "新提示"}},
        scheme_id="scheme-2",
        room_id=1,
    )
    reloader.poll()

    from src.running_state import read_running_state

    data = read_running_state(tmp_path)
    values = (data or {}).get("values") or {}
    assert "translation" not in values
    assert "prompt" not in values


def test_poll_applies_shutdown_after_live_and_clears_waiting(tmp_path):
    reloader, _, _, _, _ = make_reloader(tmp_path)
    write_hot(
        reloader.path,
        {"keep_waiting": False, "shutdown_after_live": True},
        scheme_id="scheme-1",
        room_id=1,
    )
    assert reloader.poll() is True
    assert reloader.shutdown_after_live is True
    assert reloader.keep_waiting is False

    write_hot(
        reloader.path,
        {"keep_waiting": True, "shutdown_after_live": False},
        scheme_id="scheme-1",
        room_id=1,
        seq=999,
    )
    assert reloader.poll() is True
    assert reloader.keep_waiting is True
    assert reloader.shutdown_after_live is False


def test_poll_applies_voice_filter_values(tmp_path, caplog):
    reloader, _, _, _, pipeline = make_reloader(tmp_path)
    received = {}
    pipeline.apply_hot_voice_filter = lambda v: received.update(v)
    write_hot(
        reloader.path,
        {
            "voice_filter": {
                "enable_vocal_separation": True,
                "enable_voiceprint": True,
                "similarity_threshold": 0.54,
            }
        },
        scheme_id="scheme-1",
        room_id=1,
    )
    with caplog.at_level(logging.INFO, logger="autotl.hot_reload"):
        assert reloader.poll() is True
    assert received["enable_vocal_separation"] is True
    assert received["enable_voiceprint"] is True
    assert received["similarity_threshold"] == 0.54
    assert "启用声纹过滤=开" in caplog.text


def test_poll_voice_filter_with_fake_pipeline_without_method(tmp_path):
    reloader, _, _, _, pipeline = make_reloader(tmp_path)
    write_hot(
        reloader.path,
        {"voice_filter": {"enable_voiceprint": True}},
        scheme_id="scheme-1",
        room_id=1,
    )
    assert reloader.poll() is True
    from src.running_state import read_running_state

    values = read_running_state(tmp_path)["values"]
    assert values["voice_filter"]["enable_voiceprint"] is True
