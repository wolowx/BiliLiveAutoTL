# -*- coding: utf-8 -*-
"""弹幕文本格式化：加前后缀、删末尾句号、超长按标点断句。

规则复制自现有 BiliDanmakuBridge/sender_server.py，但本文件独立，
不 import 现有项目。
"""

from __future__ import annotations

import re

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

# 有假名、汉字、字母或数字才算有效识别内容；纯标点是 VAD 切到的静音/噪声。
_TRANSLATABLE_RE = re.compile(r"[぀-ヿ一-龥々〆A-Za-z0-9０-９]")

# 本地模型在空/噪声片段上会输出这些说明或助手口吻，不应发送。
_META_EXACT = {
    "（无内容）",
    "(无内容)",
    "（沉默）",
    "(沉默)",
    "（继续沉默）",
    "（点头）",
    "（思考片刻）",
    "……（沉默）",
}
_META_PHRASES = (
    "如果用户给出了日语",
    "请随时提供",
    "我会立即将其翻译",
    "我会按照要求将其翻译",
    "严格遵守以下规则",
    "翻译结果似乎有些混乱",
    "明确的语言规范",
)


def has_translatable_content(text: str) -> bool:
    return bool(_TRANSLATABLE_RE.search(text or ""))


# 复读判定边界来自 2026-12-06 对 130 个转录文件、36589 条记录的全量统计：
# 正常译文最长同字连续 24（拟声词），没有 4 段以上的正常译文。
_RUNAWAY_MIN_LENGTH = 60
_RUNAWAY_MAX_SAME_CHAR_RUN = 40
_RUNAWAY_PATTERN_RATIO = 0.8
_RUNAWAY_MAX_PERIOD = 8


def _longest_same_char_run(text: str) -> int:
    best = 1 if text else 0
    run = 1
    for prev, char in zip(text, text[1:]):
        run = run + 1 if char == prev else 1
        best = max(best, run)
    return best


def is_runaway_repetition(text: str) -> bool:
    """模型陷入复读：同字连续过长，或同一短模式占满全文。"""
    body = "".join(str(text).split())
    if not body:
        return False
    if _longest_same_char_run(body) >= _RUNAWAY_MAX_SAME_CHAR_RUN:
        return True
    if len(body) < _RUNAWAY_MIN_LENGTH:
        return False
    for period in range(1, _RUNAWAY_MAX_PERIOD + 1):
        if len(body) < period * 2:
            continue
        unit = body[:period]
        covered = 0
        while body.startswith(unit, covered):
            covered += period
        if (
            covered >= _RUNAWAY_MIN_LENGTH
            and covered / len(body) >= _RUNAWAY_PATTERN_RATIO
        ):
            return True
    return False


def is_model_meta(text: str) -> bool:
    """识别模型输出的说明/助手口吻；只匹配固定短语，避免误伤正常台词。"""
    body = (text or "").strip().strip(EDGE_QUOTES).strip()
    if not body:
        return False
    if body in _META_EXACT:
        return True
    if any(phrase in body for phrase in _META_PHRASES):
        return True
    if (body.startswith("（") and body.endswith("）")) or (
        body.startswith("(") and body.endswith(")")
    ):
        inner = body[1:-1]
        return any(
            key in inner
            for key in ("无内容", "沉默", "点头", "思考", "翻译结果", "上下文", "语言规范")
        )
    return False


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
