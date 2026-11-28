# -*- coding: utf-8 -*-
"""弹幕文本格式化：加前后缀、删末尾句号、超长按标点断句。

规则复制自现有 BiliDanmakuBridge/sender_server.py，但本文件独立，
不 import 现有项目。
"""

from __future__ import annotations

# 优先在句末标点处断开
SPLIT_STRONG = "。！？!?；;…"
# 没有句末标点时用逗号类
SPLIT_WEAK = "，,、"
# 标点后的收尾符号跟着前一段走
CLOSERS = '」』）】》〉”’"\''

# 只删末尾句号；刻意不含半角 "."，避免误删 "等等..." 的省略号
TRAILING_PERIODS = "。．"

# 只去掉句首/句尾的引号；句中的引号（对话、强调）保留。
EDGE_QUOTES = "\"'“”‘’「」『』＂＇"


def strip_trailing_period(text: str) -> str:
    return text.rstrip(TRAILING_PERIODS).rstrip()


def strip_edge_quotes(text: str) -> str:
    """反复去掉首尾的引号和空白，中间的不动。"""
    current = text.strip()
    while True:
        stripped = current.strip(EDGE_QUOTES).strip()
        if stripped == current:
            return current
        current = stripped


def _find_cut(text: str, budget: int) -> int:
    """在 text[:budget] 里找切点，返回切点下标（标点留在前一段）。"""
    window = text[:budget]
    for puncts in (SPLIT_STRONG, SPLIT_WEAK):
        idx = max(window.rfind(p) for p in puncts)
        if idx >= 0:
            cut = idx + 1
            while cut < len(text) and text[cut] in CLOSERS:
                cut += 1
            return cut
    return budget


def format_texts(
    text: str,
    *,
    prefix: str,
    suffix: str,
    max_length: int,
    min_length: int,
    strip_period: bool,
) -> list[str]:
    """返回要发送的弹幕列表；空列表表示这条不发。

    每段加上前后缀后都不超过 max_length；max_length=0 表示不限长。
    """
    body = text.strip()
    if not body or len(body) < min_length:
        return []
    # 先过长度门槛再剥引号/句号：不改变“哪些译文会被发送”，只改发出的样子
    body = strip_edge_quotes(body)
    if strip_period:
        body = strip_trailing_period(body)
        body = strip_edge_quotes(body)
    if not body:
        return []

    budget = max_length - len(prefix) - len(suffix) if max_length else 0
    if not max_length or budget < 1 or len(body) <= budget:
        return [prefix + body + suffix]

    parts: list[str] = []
    rest = body
    while len(rest) > budget:
        cut = _find_cut(rest, budget)
        if cut <= 0:
            break
        parts.append(rest[:cut])
        rest = rest[cut:].lstrip()
    if rest:
        parts.append(rest)
    return [prefix + part + suffix for part in parts]
