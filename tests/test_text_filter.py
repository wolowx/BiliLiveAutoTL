# -*- coding: utf-8 -*-
import pytest

from src.text_filter import (
    has_meaningful_text,
    is_meta_translation,
    looks_like_chinese_source,
)


@pytest.mark.parametrize(
    "text",
    [
        "在昔年道上的朋友，如今死的死伤的伤，毫不狼狈。昆仑。",
        "件可窥天异象，甚是奇看来这也好了珍宝清。",
        "这是一句中文",
        "這是一句中文",
        "这股改造而来的邪性，兴许只要把握得到。",
        "これ偶去了什么晋级幻术师巨落，至今下落不明。",
        "你若再笑一便舌 を 少しずつそぎ落とす。",
    ],
)
def test_detects_chinese_source(text):
    assert looks_like_chinese_source(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "",
        "これはテストです",
        "テスト",
        "了解",
        "東京都渋谷区",
        "2024年、東京でライブ",
        "これは中文です",
        "これは東京大学のテストです",
        "終了しました",
        "東京都渋谷区神宮前",
    ],
)
def test_does_not_skip_japanese_source(text):
    assert looks_like_chinese_source(text) is False


@pytest.mark.parametrize(
    "text",
    [
        "这是中文，跳过",
        "这句是中文 跳过",
        "这句也是中文 跳过",
        "原文是中文，无需翻译",
        "中文，跳过",
        "跳过",
        "无需翻译",
        "（无需翻译）",
        "(无需翻译)",
        "【无需翻译】",
        "「无需翻译」",
        "（跳过）",
        "这句是中文",
        "这是中文",
        "这句也是中文",
        "有中文版吗",
        "这是中文的发音",
        "中文",
        "這句話是中文，跳過",
    ],
)
def test_detects_meta_translation(text):
    assert is_meta_translation(text) is True


@pytest.mark.parametrize(
    "text",
    [
        "然后这里就跳过去吧，感觉像是Boss战",
        "晚上好，感谢SC",
        "跳过这里",
        "测试",
        "",
    ],
)
def test_keeps_real_translation(text):
    assert is_meta_translation(text) is False


@pytest.mark.parametrize(
    "text,expected",
    [
        ("。", False),
        ("…！？", False),
        ("（ ）", False),
        ("そうですね", True),
        ("中文", True),
        ("123", True),
    ],
)
def test_has_meaningful_text(text, expected):
    assert has_meaningful_text(text) is expected
