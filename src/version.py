# -*- coding: utf-8 -*-
"""读取当前代码的 git 版本，启动时写进日志，方便确认跑的是哪一版。"""

from __future__ import annotations

import re
from pathlib import Path

_COMMIT_RE = re.compile(r"[0-9a-fA-F]{7,40}")


def _git_dir(root: Path) -> Path:
    git = Path(root) / ".git"
    if git.is_file():
        try:
            text = git.read_text(encoding="utf-8").strip()
        except OSError:
            return git
        if text.startswith("gitdir:"):
            target = Path(text.split(":", 1)[1].strip())
            if not target.is_absolute():
                target = Path(root) / target
            return target
    return git


def _read_ref(git: Path, ref: str) -> str:
    ref_path = git / ref
    try:
        return ref_path.read_text(encoding="utf-8").strip()
    except OSError:
        pass

    packed = git / "packed-refs"
    try:
        for line in packed.read_text(encoding="utf-8").splitlines():
            parts = line.strip().split()
            if len(parts) == 2 and parts[1] == ref:
                return parts[0]
    except OSError:
        pass
    return ""


def read_git_version(root: Path) -> str:
    git = _git_dir(Path(root))
    try:
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
    except OSError:
        return "unknown"

    ref = None
    if head.startswith("ref: "):
        ref = head[5:].strip()
        commit = _read_ref(git, ref)
    else:
        commit = head

    match = _COMMIT_RE.search(commit)
    if not match:
        return "unknown"
    short = match.group(0)[:7].lower()
    if ref and ref.startswith("refs/heads/"):
        return f"{ref[len('refs/heads/'):]}@{short}"
    return short


def describe_version(root: Path) -> str:
    version = read_git_version(root)
    return f"commit {version}" if version != "unknown" else "commit 未知"
