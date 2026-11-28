# -*- coding: utf-8 -*-
from src.text_split import format_texts


def fmt(text, **kwargs):
    opts = dict(
        prefix="【",
        suffix="】",
        max_length=40,
        min_length=2,
        strip_period=True,
    )
    opts.update(kwargs)
    return format_texts(text, **opts)


def test_short_text_adds_brackets():
    assert fmt("世界。") == ["【世界】"]


def test_strips_trailing_period_only():
    assert fmt("世界。好。") == ["【世界。好】"]


def test_too_short_returns_empty():
    assert fmt("嗯") == []


def test_min_length_checked_before_stripping():
    # 先按原文长度过 min_length，再剥句号；所以「嗯。」会变成「【嗯】」
    assert fmt("嗯。") == ["【嗯】"]


def test_long_text_splits_at_strong_punctuation():
    text = "あ" * 30 + "。" + "い" * 30
    parts = fmt(text)
    assert len(parts) == 2
    assert parts[0].startswith("【") and parts[0].endswith("】")
    assert "。" in parts[0]
    assert parts[1].startswith("【") and parts[1].endswith("】")


def test_long_text_splits_at_weak_punctuation_when_no_strong():
    text = "あ" * 20 + "，" + "い" * 20
    parts = fmt(text)
    assert len(parts) == 2
    assert "，" in parts[0]


def test_long_text_hard_cuts_without_punctuation():
    text = "あ" * 50
    parts = fmt(text)
    assert len(parts) == 2
    body = "".join(p[1:-1] for p in parts)
    assert body == text


def test_each_part_with_brackets_is_within_max_length():
    text = "あ" * 100
    parts = fmt(text)
    assert all(len(p) <= 40 for p in parts)
    assert "".join(p[1:-1] for p in parts) == text


def test_empty_prefix_and_suffix_supported():
    assert fmt("あ" * 10, prefix="", suffix="") == ["あ" * 10]


def test_closing_brackets_stay_with_previous_part():
    text = "あ" * 30 + "。」" + "い" * 30
    parts = fmt(text)
    assert len(parts) == 2
    assert parts[0].endswith("。」】")


def test_zero_max_length_means_unlimited():
    text = "あ" * 100
    assert fmt(text, max_length=0) == ["【" + text + "】"]


def test_strip_period_false_keeps_trailing_period():
    assert fmt("世界。", strip_period=False) == ["【世界。】"]


def test_strips_edge_quotes_but_keeps_inner_quotes():
    assert fmt("“世界”") == ["【世界】"]
    assert fmt("「世界」") == ["【世界】"]
    assert fmt('"世界"') == ["【世界】"]
    assert fmt("他说“世界”啊") == ["【他说“世界”啊】"]


def test_strips_quotes_around_trailing_period():
    assert fmt("“世界。”") == ["【世界】"]
    assert fmt("「世界」。") == ["【世界】"]


def test_quote_only_text_is_not_sent():
    assert fmt("“”") == []
