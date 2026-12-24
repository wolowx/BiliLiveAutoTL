# -*- coding: utf-8 -*-
"""翻译前的本地过滤：手动不翻译清单 + 自动重复台词检测。

命中后不调用翻译 API、不扣 token，也不写入翻译上下文。
自动检测按当前房间跨场次累计计数，记录保存在
data/自动跳过记录/{房间号}.json。
"""

from __future__ import annotations

import difflib
import json
import logging
import re
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

MANUAL_FILE_SUFFIX = "不翻译台词.txt"
REPEAT_STATE_DIR_NAME = "自动跳过记录"
REPEAT_STATE_VERSION = 1
MAX_REPEAT_ENTRIES = 2000
SAVE_INTERVAL_SECONDS = 1.0

SKIP_DEFAULTS = {
    "enabled": True,
    "repeat_threshold": 3,
    "min_length": 6,
    "similarity_threshold": 0.9,
    "session_only": False,
}

_PUNCT_RE = re.compile(
    r"[。！？!?、，,.;；:：…~～\"'“”‘’（）()【】\[\]『』〈〉《》・·\-—―\s]+"
)
_CONTAINS_PREFIXES = ("含:", "含：")


def normalize_line(text: str) -> str:
    """归一化：NFKC、去空白和标点、片假名转平假名、ASCII 转小写。"""
    value = unicodedata.normalize("NFKC", str(text or ""))
    value = _PUNCT_RE.sub("", value)
    folded = []
    for char in value:
        code = ord(char)
        if 0x30A1 <= code <= 0x30F6:
            char = chr(code - 0x60)
        folded.append(char.lower())
    return "".join(folded)


def similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def manual_skip_path(base_dir: Path, room_id: int) -> Path:
    return Path(base_dir) / f"{int(room_id)}{MANUAL_FILE_SUFFIX}"


def repeat_state_dir(base_dir: Path) -> Path:
    return Path(base_dir) / "data" / REPEAT_STATE_DIR_NAME


def repeat_state_path(base_dir: Path, room_id: int) -> Path:
    return repeat_state_dir(base_dir) / f"{int(room_id)}.json"


def delete_repeat_state(base_dir: Path, room_id: int) -> bool:
    """删除某个直播间的自动跳过记录；返回是否真的删除了文件。"""
    path = repeat_state_path(base_dir, room_id)
    try:
        path.unlink()
    except FileNotFoundError:
        return False
    return True


@dataclass(frozen=True)
class ManualRule:
    kind: str  # exact / contains / whitelist
    raw: str
    normalized: str


def parse_manual_rules(text: str) -> list[ManualRule]:
    rules: list[ManualRule] = []
    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("!"):
            raw = line[1:].strip()
            normalized = normalize_line(raw)
            if normalized:
                rules.append(ManualRule("whitelist", raw, normalized))
            continue
        prefix = next(
            (item for item in _CONTAINS_PREFIXES if line.startswith(item)),
            "",
        )
        if prefix:
            raw = line[len(prefix) :].strip()
            normalized = normalize_line(raw)
            if normalized:
                rules.append(ManualRule("contains", raw, normalized))
            continue
        normalized = normalize_line(line)
        if normalized:
            rules.append(ManualRule("exact", line, normalized))
    return rules


@dataclass
class RepeatEntry:
    norm: str
    original: str
    count: int = 1
    translation: str = ""
    last_seen: float = 0.0


@dataclass
class SkipDecision:
    kind: str  # manual / auto
    reason: str
    matched: str
    similarity: float
    count: int
    translation: str = ""


def _bounded_int(value, default: int, low: int, high: int) -> int:
    try:
        if isinstance(value, bool):
            raise ValueError
        number = int(value)
    except (TypeError, ValueError):
        number = int(default)
    return min(high, max(low, number))


def _bounded_float(value, default: float, low: float, high: float) -> float:
    try:
        if isinstance(value, bool):
            raise ValueError
        number = float(value)
    except (TypeError, ValueError):
        number = float(default)
    if number != number:  # NaN
        number = float(default)
    return min(high, max(low, number))


class SkipLineFilter:
    """按当前房间执行手动清单和自动重复跳过。"""

    def __init__(self, base_dir: Path, room_id: int, config: dict | None = None):
        self.base_dir = Path(base_dir)
        self.room_id = int(room_id or 0)
        self.manual_path = manual_skip_path(self.base_dir, self.room_id)
        self._manual_sig = object()
        self._rules: list[ManualRule] = []
        self.enabled = bool(SKIP_DEFAULTS["enabled"])
        self.auto_detect = True
        self.repeat_threshold = int(SKIP_DEFAULTS["repeat_threshold"])
        self.min_length = int(SKIP_DEFAULTS["min_length"])
        self.similarity_threshold = float(
            SKIP_DEFAULTS["similarity_threshold"]
        )
        self.log_skipped = True
        self.session_only = bool(SKIP_DEFAULTS["session_only"])
        self.apply_config(config or {})
        self._refresh_manual(force=True)

        self._entries: list[RepeatEntry] = []
        self._by_norm: dict[str, RepeatEntry] = {}
        self._dirty = False
        self._last_save = 0.0
        self._load_entries()

        self._translations: dict[str, str] = {}
        self._translation_misses: set[str] = set()
        self._history_loaded = False
        self._history_translations: dict[str, str] = {}
        self._history_buckets: dict[int, list[str]] = {}

    # ------------------------------------------------------------ 配置/房间
    def apply_config(self, values: dict) -> None:
        if not isinstance(values, dict):
            return
        value = values.get("enabled")
        if isinstance(value, bool):
            self.enabled = value
        # 自动跳过重复台词跟随台词过滤自动启用，跳过日志固定开启。
        self.auto_detect = True
        self.log_skipped = True
        session_only = values.get("session_only")
        if isinstance(session_only, bool):
            if hasattr(self, "_entries"):
                self._set_session_only(session_only)
            else:
                self.session_only = session_only
        if "repeat_threshold" in values:
            self.repeat_threshold = _bounded_int(
                values.get("repeat_threshold"),
                self.repeat_threshold,
                2,
                20,
            )
        if "min_length" in values:
            self.min_length = _bounded_int(
                values.get("min_length"),
                self.min_length,
                0,
                100,
            )
        if "similarity_threshold" in values:
            self.similarity_threshold = _bounded_float(
                values.get("similarity_threshold"),
                self.similarity_threshold,
                0.0,
                1.0,
            )
        self._refresh_manual()

    def _set_session_only(self, value: bool) -> None:
        if value == self.session_only:
            return
        if value:
            self.flush()
            self.session_only = True
            self._entries.clear()
            self._by_norm.clear()
            self._dirty = False
        else:
            self.session_only = False
            self._dirty = False
            self._load_entries()

    def set_room(self, room_id: int) -> None:
        room = int(room_id or 0)
        if room == self.room_id:
            return
        self.flush()
        self.room_id = room
        self.manual_path = manual_skip_path(self.base_dir, room)
        self._refresh_manual(force=True)
        self._entries.clear()
        self._by_norm.clear()
        self._dirty = False
        self._last_save = 0.0
        self._load_entries()
        self._translations.clear()
        self._translation_misses.clear()
        self._history_loaded = False
        self._history_translations.clear()
        self._history_buckets.clear()

    # ---------------------------------------------------------------- 持久化
    def _load_entries(self) -> None:
        self._entries = []
        self._by_norm = {}
        if self.session_only or self.room_id <= 0:
            return
        path = repeat_state_path(self.base_dir, self.room_id)
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as exc:
            log.warning("读取自动跳过记录失败 %s: %s", path, exc)
            return
        items = raw.get("entries") if isinstance(raw, dict) else None
        if not isinstance(items, list):
            return
        for item in items:
            if not isinstance(item, dict):
                continue
            norm = item.get("norm")
            if not isinstance(norm, str) or not norm:
                continue
            try:
                if isinstance(item.get("count"), bool):
                    raise ValueError
                count = max(1, int(item.get("count", 1)))
            except (TypeError, ValueError):
                count = 1
            original = item.get("original")
            translation = item.get("translation")
            try:
                if isinstance(item.get("last_seen"), bool):
                    raise ValueError
                last_seen = float(item.get("last_seen", 0.0))
            except (TypeError, ValueError):
                last_seen = 0.0
            entry = RepeatEntry(
                norm=norm,
                original=str(original) if original is not None else norm,
                count=count,
                translation=str(translation or ""),
                last_seen=last_seen,
            )
            existing = self._by_norm.get(norm)
            if existing is not None:
                if entry.count >= existing.count:
                    existing.original = entry.original
                    existing.count = entry.count
                    if entry.translation:
                        existing.translation = entry.translation
                    existing.last_seen = max(
                        existing.last_seen, entry.last_seen
                    )
                continue
            self._entries.append(entry)
            self._by_norm[norm] = entry
        self._prune_entries()

    def _prune_entries(self) -> None:
        if len(self._entries) <= MAX_REPEAT_ENTRIES:
            return
        keep = sorted(
            self._entries,
            key=lambda entry: (entry.count, entry.last_seen),
            reverse=True,
        )[:MAX_REPEAT_ENTRIES]
        keep_ids = {id(entry) for entry in keep}
        self._entries = [
            entry for entry in self._entries if id(entry) in keep_ids
        ]
        self._by_norm = {entry.norm: entry for entry in self._entries}

    def _save_entries(self) -> None:
        if self.session_only or self.room_id <= 0:
            self._dirty = False
            return
        path = repeat_state_path(self.base_dir, self.room_id)
        payload = {
            "version": REPEAT_STATE_VERSION,
            "room_id": self.room_id,
            "entries": [
                {
                    "norm": entry.norm,
                    "original": entry.original,
                    "count": int(entry.count),
                    "translation": entry.translation,
                    "last_seen": round(float(entry.last_seen), 3),
                }
                for entry in self._entries
            ],
        }
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_name(path.name + ".tmp")
            temp.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            temp.replace(path)
        except OSError as exc:
            log.warning("保存自动跳过记录失败 %s: %s", path, exc)
            return
        self._dirty = False
        self._last_save = time.monotonic()

    def _maybe_save(self) -> None:
        if self.session_only:
            self._dirty = False
            return
        if not self._dirty:
            return
        now = time.monotonic()
        if now - self._last_save >= SAVE_INTERVAL_SECONDS:
            self._save_entries()

    def flush(self) -> None:
        """跨场次模式下把当前房间的自动跳过计数写入磁盘。"""
        if self.session_only:
            self._dirty = False
            return
        if self._dirty:
            self._save_entries()

    # ---------------------------------------------------------------- 手动清单
    def _refresh_manual(self, force: bool = False) -> None:
        path = self.manual_path
        try:
            stat = path.stat()
            signature = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            signature = None
        if not force and signature == self._manual_sig:
            return
        self._manual_sig = signature
        if signature is None:
            self._rules = []
            return
        try:
            text = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError):
            self._rules = []
            return
        self._rules = parse_manual_rules(text)

    def _rule_ratio(self, norm: str, rule: ManualRule) -> float:
        if norm == rule.normalized:
            return 1.0
        if self.similarity_threshold <= 0:
            return 0.0
        if len(norm) < 2 or len(rule.normalized) < 2:
            return 0.0
        ratio = similarity(norm, rule.normalized)
        if ratio >= self.similarity_threshold:
            return ratio
        return 0.0

    def _match_manual(
        self, norm: str
    ) -> tuple[ManualRule, float, str] | None:
        best: tuple[ManualRule, float] | None = None
        for rule in self._rules:
            if rule.kind != "exact":
                continue
            ratio = self._rule_ratio(norm, rule)
            if ratio > 0 and (best is None or ratio > best[1]):
                best = (rule, ratio)
        if best is not None:
            rule, ratio = best
            reason = "整句" if ratio >= 1.0 else f"整句相似 {ratio:.2f}"
            return rule, ratio, reason
        for rule in self._rules:
            if rule.kind != "contains":
                continue
            if rule.normalized and rule.normalized in norm:
                return rule, 1.0, f"包含 {rule.raw}"
        return None

    # ---------------------------------------------------------------- 自动计数
    def _candidate_ok(self, norm: str, entry: RepeatEntry) -> bool:
        if entry.count < 2:
            return False
        if self.similarity_threshold <= 0:
            return False
        if len(norm) < 2 or len(entry.norm) < 2:
            return False
        shortest = min(len(norm), len(entry.norm))
        longest = max(len(norm), len(entry.norm))
        if 2.0 * shortest / (shortest + longest) < self.similarity_threshold:
            return False
        return True

    def _best_repeat_entry(
        self, norm: str
    ) -> tuple[RepeatEntry, float] | None:
        best: tuple[RepeatEntry, float] | None = None
        for entry in self._entries:
            if not self._candidate_ok(norm, entry):
                continue
            ratio = difflib.SequenceMatcher(
                None, norm, entry.norm
            ).ratio()
            if ratio >= self.similarity_threshold and (
                best is None or ratio > best[1]
            ):
                best = (entry, ratio)
        return best

    # ---------------------------------------------------------------- 译文缓存
    def remember_translation(self, text: str, translation: str) -> None:
        norm = normalize_line(text)
        value = str(translation or "").strip()
        if not norm or not value:
            return
        self._translations[norm] = value
        self._translation_misses.discard(norm)
        entry = self._by_norm.get(norm)
        if entry is not None and entry.translation != value:
            entry.translation = value
            self._dirty = True
            self._maybe_save()

    def _best_similar_translation(
        self, norm: str, table: dict[str, str], buckets=None
    ) -> str:
        if self.similarity_threshold <= 0 or len(norm) < 2:
            return ""
        threshold = self.similarity_threshold
        low = max(2, int(len(norm) * (threshold / (2.0 - threshold))) - 1)
        high = int(len(norm) * ((2.0 - threshold) / threshold)) + 1
        if buckets is not None:
            candidates = []
            for length in range(max(2, low), high + 1):
                candidates.extend(buckets.get(length, ()))
        else:
            candidates = [
                key
                for key in table
                if low <= len(key) <= high and len(key) >= 2
            ]
        best_value = ""
        best_ratio = 0.0
        for key in candidates:
            if key == norm:
                return table[key]
            if len(key) < 2:
                continue
            if 2.0 * min(len(norm), len(key)) / (
                len(norm) + len(key)
            ) < threshold:
                continue
            ratio = difflib.SequenceMatcher(None, norm, key).ratio()
            if ratio >= threshold and ratio > best_ratio:
                best_ratio = ratio
                best_value = table[key]
        return best_value

    def _load_history_translations(self) -> None:
        if self._history_loaded:
            return
        self._history_loaded = True
        root = self.base_dir / "data" / "transcripts"
        try:
            files = sorted(root.glob("live_*.txt"))
        except OSError:
            return
        table = self._history_translations
        buckets: dict[int, list[str]] = {}
        for path in files:
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            original = ""
            for line in text.splitlines():
                if "原文：" in line and line.lstrip().startswith("["):
                    original = line.split("原文：", 1)[1].strip()
                    continue
                if "译文：" in line and original:
                    translation = line.split("译文：", 1)[1].strip()
                    norm = normalize_line(original)
                    if norm and translation:
                        table[norm] = translation
                    original = ""
        for key in table:
            buckets.setdefault(len(key), []).append(key)
        self._history_buckets = buckets

    def _lookup_translation(self, norm: str) -> str:
        if norm in self._translations:
            return self._translations[norm]
        if norm in self._translation_misses:
            return ""
        found = self._best_similar_translation(norm, self._translations)
        if not found:
            self._load_history_translations()
            if norm in self._history_translations:
                found = self._history_translations[norm]
            else:
                found = self._best_similar_translation(
                    norm, self._history_translations, self._history_buckets
                )
        if found:
            self._translations[norm] = found
            return found
        self._translation_misses.add(norm)
        return ""

    # ---------------------------------------------------------------- 判定入口
    def evaluate(self, text: str) -> SkipDecision | None:
        if not self.enabled:
            return None
        norm = normalize_line(text)
        if not norm:
            return None
        self._refresh_manual()

        for rule in self._rules:
            if rule.kind == "whitelist" and self._rule_ratio(norm, rule):
                return None

        manual = self._match_manual(norm)
        if manual is not None:
            rule, ratio, reason = manual
            return SkipDecision(
                kind="manual",
                reason=reason,
                matched=rule.raw,
                similarity=ratio,
                count=0,
                translation=self._lookup_translation(norm),
            )

        if self.min_length > 0 and len(norm) < self.min_length:
            return None

        now = time.time()
        entry = self._by_norm.get(norm)
        ratio = 1.0
        matched = ""
        if entry is not None:
            entry.count += 1
            entry.last_seen = now
            matched = entry.original
            self._dirty = True
            self._maybe_save()
        else:
            best = self._best_repeat_entry(norm)
            if best is not None:
                entry, ratio = best
                entry.count += 1
                entry.last_seen = now
                matched = entry.original
                self._dirty = True
                self._maybe_save()
            else:
                entry = RepeatEntry(
                    norm=norm, original=str(text), last_seen=now
                )
                self._entries.append(entry)
                self._by_norm[norm] = entry
                self._prune_entries()
                self._dirty = True
                self._maybe_save()
                return None
        if entry.count < self.repeat_threshold:
            return None
        translation = entry.translation or self._lookup_translation(norm)
        return SkipDecision(
            kind="auto",
            reason=f"第 {entry.count} 次",
            matched=matched,
            similarity=ratio,
            count=entry.count,
            translation=translation,
        )


def format_skip_log(text: str, decision: SkipDecision) -> str:
    kind = "手动清单" if decision.kind == "manual" else "自动重复"
    original = str(text).replace("\r", " ").replace("\n", " ").strip()
    translation = (
        str(decision.translation).replace("\r", " ").replace("\n", " ").strip()
        or "（无缓存）"
    )
    details = [f"命中={decision.matched}"]
    if decision.similarity > 0:
        details.append(f"相似度={decision.similarity:.2f}")
    if decision.reason:
        details.append(decision.reason)
    return (
        f"跳过翻译[{kind}] 原文：{original} 译文：{translation}"
        f"（{'，'.join(details)}）"
    )
