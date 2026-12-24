# -*- coding: utf-8 -*-
import json

from src.skip_lines import (
    SkipDecision,
    SkipLineFilter,
    delete_repeat_state,
    format_skip_log,
    manual_skip_path,
    normalize_line,
    parse_manual_rules,
    repeat_state_path,
    similarity,
)


def test_normalize_line_folds_width_punctuation_and_katakana():
    assert normalize_line("１回じゃ、終わらないよ！") == "1回じゃ終わらないよ"
    assert normalize_line("オッケー！") == "おっけー"
    assert normalize_line("  ") == ""


def test_parse_manual_rules_supports_comments_contains_and_whitelist():
    rules = parse_manual_rules(
        "# 注释\n\n1回じゃ終わらないよ\n含:石火\n含：光\n!ありがとう\n"
    )
    assert [(rule.kind, rule.raw, rule.normalized) for rule in rules] == [
        ("exact", "1回じゃ終わらないよ", "1回じゃ終わらないよ"),
        ("contains", "石火", "石火"),
        ("contains", "光", "光"),
        ("whitelist", "ありがとう", "ありがとう"),
    ]


def test_manual_exact_fuzzy_contains_and_whitelist(tmp_path):
    path = manual_skip_path(tmp_path, 24481463)
    path.write_text(
        "# 手动清单\n1回じゃ終わらないよ\n含:石火\n!ありがとう\n",
        encoding="utf-8",
    )
    skip = SkipLineFilter(
        tmp_path,
        24481463,
        {"min_length": 100, "repeat_threshold": 3},
    )
    decision = skip.evaluate("1回じゃ終わらないよ")
    assert decision is not None
    assert decision.kind == "manual"
    assert decision.matched == "1回じゃ終わらないよ"

    # 轻微不同：数字 1 和汉字 一，相似度 0.90
    near = skip.evaluate("一回じゃ終わらないよ")
    assert near is not None
    assert near.kind == "manual"
    assert near.similarity >= 0.9

    contains = skip.evaluate("電行石火じゃ")
    assert contains is not None
    assert contains.kind == "manual"
    assert "石火" in contains.reason

    # 最长字数 100，但白名单优先，绝不自动跳过
    for _ in range(4):
        assert skip.evaluate("ありがとう") is None


def test_auto_skip_after_threshold_and_uses_cached_translation(tmp_path):
    skip = SkipLineFilter(
        tmp_path,
        24481463,
        {"repeat_threshold": 3, "min_length": 6, "similarity_threshold": 0.9},
    )
    line = "1回じゃ終わらないよ"
    assert skip.evaluate(line) is None
    skip.remember_translation(line, "不会一次就结束的")
    assert skip.evaluate(line) is None
    decision = skip.evaluate(line)
    assert decision is not None
    assert decision.kind == "auto"
    assert decision.count == 3
    assert decision.translation == "不会一次就结束的"
    log = format_skip_log(line, decision)
    assert "跳过翻译[自动重复]" in log
    assert "原文：1回じゃ終わらないよ" in log
    assert "译文：不会一次就结束的" in log
    assert "第 3 次" in log

    again = skip.evaluate(line)
    assert again is not None
    assert again.count == 4


def test_auto_skip_merges_similar_asr_variants(tmp_path):
    skip = SkipLineFilter(
        tmp_path,
        24481463,
        {"repeat_threshold": 3, "min_length": 6, "similarity_threshold": 0.9},
    )
    line = "1回じゃ終わらないよ"
    assert skip.evaluate(line) is None
    skip.remember_translation(line, "不会一次就结束的")
    assert skip.evaluate(line) is None
    decision = skip.evaluate("一回じゃ終わらないよ")
    assert decision is not None
    assert decision.kind == "auto"
    assert decision.similarity >= 0.9
    assert decision.translation == "不会一次就结束的"


def test_auto_skip_respects_min_length_and_threshold_config(tmp_path):
    skip = SkipLineFilter(
        tmp_path,
        1,
        {"repeat_threshold": 3, "min_length": 6},
    )
    for _ in range(5):
        assert skip.evaluate("ありがとう") is None

    skip.apply_config({"min_length": 0, "repeat_threshold": 2})
    assert skip.evaluate("ありがとう") is None
    decision = skip.evaluate("ありがとう")
    assert decision is not None
    assert decision.kind == "auto"
    assert decision.count == 2


def test_disabled_filter_never_skips(tmp_path):
    skip = SkipLineFilter(
        tmp_path, 1, {"enabled": False, "min_length": 0, "repeat_threshold": 2}
    )
    line = "1回じゃ終わらないよ"
    for _ in range(5):
        assert skip.evaluate(line) is None


def test_manual_skip_reads_translation_from_history(tmp_path):
    transcripts = tmp_path / "data" / "transcripts"
    transcripts.mkdir(parents=True)
    (transcripts / "live_20261220_120000.txt").write_text(
        "[12:00:00] 原文：1回じゃ終わらないよ\n"
        "          译文：不会一次就结束的\n\n",
        encoding="utf-8",
    )
    manual_skip_path(tmp_path, 24481463).write_text(
        "1回じゃ終わらないよ\n", encoding="utf-8"
    )
    skip = SkipLineFilter(tmp_path, 24481463, {"min_length": 6})
    decision = skip.evaluate("一回じゃ終わらないよ")
    assert decision is not None
    assert decision.kind == "manual"
    assert decision.translation == "不会一次就结束的"


def test_similarity_ignores_case_and_width():
    assert similarity(normalize_line("ＡＢＣ！"), normalize_line("abc")) == 1.0
    assert similarity("abc", "abd") < 1.0


def test_manual_file_hot_reloads_when_changed(tmp_path):
    path = manual_skip_path(tmp_path, 1)
    skip = SkipLineFilter(tmp_path, 1, {"min_length": 6})
    assert skip.evaluate("1回じゃ終わらないよ") is None
    path.write_text("1回じゃ終わらないよ\n", encoding="utf-8")
    decision = skip.evaluate("1回じゃ終わらないよ")
    assert decision is not None
    assert decision.kind == "manual"


def test_auto_skip_counts_persist_across_sessions_for_same_room(tmp_path):
    line = "1回じゃ終わらないよ"
    config = {
        "repeat_threshold": 3,
        "min_length": 6,
        "similarity_threshold": 0.9,
    }
    first = SkipLineFilter(tmp_path, 24481463, config)
    assert first.evaluate(line) is None
    first.remember_translation(line, "不会一次就结束的")
    first.flush()

    state_path = repeat_state_path(tmp_path, 24481463)
    saved = json.loads(state_path.read_text(encoding="utf-8"))
    assert saved["version"] == 1
    assert saved["room_id"] == 24481463
    assert saved["entries"][0]["norm"] == normalize_line(line)
    assert saved["entries"][0]["count"] == 1
    assert saved["entries"][0]["translation"] == "不会一次就结束的"

    # 新进程/新场次：第 2 次仍翻译，第 3 次沿用跨场次计数直接跳过。
    second = SkipLineFilter(tmp_path, 24481463, config)
    assert second.evaluate(line) is None
    decision = second.evaluate(line)
    assert decision is not None
    assert decision.kind == "auto"
    assert decision.count == 3
    assert decision.reason == "第 3 次"
    assert decision.translation == "不会一次就结束的"
    second.flush()

    third = SkipLineFilter(tmp_path, 24481463, config)
    again = third.evaluate(line)
    assert again is not None
    assert again.count == 4


def test_auto_skip_records_are_isolated_per_room_and_switchable(tmp_path):
    line = "スキルはまだ終わらない"
    config = {"repeat_threshold": 3, "min_length": 6}
    room_a = SkipLineFilter(tmp_path, 111, config)
    assert room_a.evaluate(line) is None
    room_a.flush()

    room_b = SkipLineFilter(tmp_path, 222, config)
    assert room_b.evaluate(line) is None
    assert room_b.evaluate(line) is None
    room_b.flush()

    room_b.set_room(111)
    assert room_b.evaluate(line) is None
    decision = room_b.evaluate(line)
    assert decision is not None
    assert decision.kind == "auto"
    assert decision.count == 3
    assert repeat_state_path(tmp_path, 111).exists()
    assert repeat_state_path(tmp_path, 222).exists()


def test_session_only_accumulates_per_instance_and_does_not_persist(tmp_path):
    line = "1回じゃ終わらないよ"
    config = {
        "repeat_threshold": 3,
        "min_length": 6,
        "session_only": True,
    }
    first = SkipLineFilter(tmp_path, 24481463, config)
    assert first.evaluate(line) is None
    first.remember_translation(line, "不会一次就结束的")
    assert first.evaluate(line) is None
    decision = first.evaluate(line)
    assert decision is not None
    assert decision.count == 3
    first.flush()
    assert not repeat_state_path(tmp_path, 24481463).exists()

    second = SkipLineFilter(tmp_path, 24481463, config)
    assert second.evaluate(line) is None
    assert second.evaluate(line) is None
    again = second.evaluate(line)
    assert again is not None
    assert again.count == 3


def test_session_only_ignores_existing_cross_session_counts(tmp_path):
    line = "1回じゃ終わらないよ"
    cross = SkipLineFilter(
        tmp_path,
        24481463,
        {"repeat_threshold": 3, "min_length": 6},
    )
    for _ in range(3):
        cross.evaluate(line)
    cross.flush()
    assert repeat_state_path(tmp_path, 24481463).exists()

    session = SkipLineFilter(
        tmp_path,
        24481463,
        {"repeat_threshold": 3, "min_length": 6, "session_only": True},
    )
    assert session.evaluate(line) is None
    assert session.evaluate(line) is None
    decision = session.evaluate(line)
    assert decision is not None
    assert decision.count == 3


def test_auto_skip_and_skip_log_are_fixed_enabled(tmp_path):
    line = "1回じゃ終わらないよ"
    skip = SkipLineFilter(
        tmp_path,
        1,
        {
            "enabled": True,
            "auto_detect": False,
            "log_skipped": False,
            "repeat_threshold": 2,
            "min_length": 6,
        },
    )
    assert skip.evaluate(line) is None
    decision = skip.evaluate(line)
    assert decision is not None
    assert decision.kind == "auto"
    assert skip.auto_detect is True
    assert skip.log_skipped is True


def test_delete_repeat_state_removes_only_target_room(tmp_path):
    config = {"repeat_threshold": 3, "min_length": 6}
    for room_id in (111, 222):
        skip = SkipLineFilter(tmp_path, room_id, config)
        skip.evaluate("1回じゃ終わらないよ")
        skip.flush()

    assert delete_repeat_state(tmp_path, 111) is True
    assert not repeat_state_path(tmp_path, 111).exists()
    assert repeat_state_path(tmp_path, 222).exists()
    assert delete_repeat_state(tmp_path, 111) is False


def test_corrupt_repeat_state_file_is_ignored(tmp_path):
    path = repeat_state_path(tmp_path, 333)
    path.parent.mkdir(parents=True)
    path.write_text("{bad json", encoding="utf-8")
    skip = SkipLineFilter(
        tmp_path, 333, {"repeat_threshold": 2, "min_length": 0}
    )
    assert skip.evaluate("テスト台詞") is None
    decision = skip.evaluate("テスト台詞")
    assert decision is not None
    assert decision.kind == "auto"
    assert decision.count == 2


def test_format_skip_log_handles_missing_translation():
    decision = SkipDecision(
        kind="manual",
        reason="整句",
        matched="x",
        similarity=1.0,
        count=0,
        translation="",
    )
    text = format_skip_log("x", decision)
    assert "原文：x" in text
    assert "译文：（无缓存）" in text
