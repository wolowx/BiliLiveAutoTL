# -*- coding: utf-8 -*-
"""在翻译前后做两道过滤：中文原文不发，模型的“跳过”说明也不发。"""

from __future__ import annotations

import re

_KANA_RE = re.compile(r"[぀-ヿ]")
_HAN_RE = re.compile(r"[一-鿿]")
_MEANINGFUL_RE = re.compile(r"[0-9A-Za-z぀-ヿ㐀-䶿一-鿿]")
_EDGE_CHARS = " \t\r\n。．.!！?？,，、;；:：()（）[]【】「」『』<>《》\"'“”‘’"

# 这些简体/繁体字通常不会出现在日语文本里，作为中文的强提示。
_CHINESE_HINTS = set(
    "这這说說没沒们們帮幫么麼为為与與从從后後发發现現实實际際"
    "对對开開关關听聽讲講让讓觉覺"
)

_SKIP_WORDS = ("跳过", "略过", "跳過", "略過", "忽略", "无需", "無須", "不用", "不需要", "不必")
_WHOLE_SKIP_RE = re.compile(
    r"(跳过|略过|跳過|略過|无需翻译|無須翻譯|不需要翻译|不用翻译|"
    r"跳过这句|跳过此句|跳過這句|跳過此句)"
)


def has_meaningful_text(text: str) -> bool:
    """排除 ASR 只吐出“。”“…！？”这类标点的空句。"""
    return bool(_MEANINGFUL_RE.search(text or ""))


def looks_like_chinese_source(text: str) -> bool:
    """判断 ASR 结果是否明显是中文；日语通常至少有一个假名。"""
    compact = re.sub(r"\s+", "", text or "")
    if not compact:
        return False
    if _KANA_RE.search(compact):
        return False

    han = len(_HAN_RE.findall(compact))
    if han < 4:
        return False
    if any(char in _CHINESE_HINTS for char in compact):
        return True
    # 没有假名、没有中文特征字时，只有很长的纯汉字句或带中文逗号才判为中文，
    # 避免把“東京都渋谷区”这类日语汉字地名误跳过。
    if "，" in compact and han >= 4:
        return True
    return han >= 10


def is_meta_translation(text: str) -> bool:
    """识别模型输出的“这是中文，跳过”之类说明，而不是真正译文。"""
    compact = re.sub(r"\s+", "", text or "").strip(_EDGE_CHARS)
    if not compact:
        return False

    if _WHOLE_SKIP_RE.fullmatch(compact):
        return True

    lower = compact.lower()
    if "中文" in compact or "汉语" in compact or "chinese" in lower:
        if any(word in compact for word in _SKIP_WORDS):
            return True
    return False
