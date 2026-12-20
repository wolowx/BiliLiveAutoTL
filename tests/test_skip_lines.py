# -*- coding: utf-8 -*-
from src.skip_lines import (
    SkipDecision,
    SkipLineFilter,
    format_skip_log,
    manual_skip_path,
    normalize_line,
    parse_manual_rules,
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
