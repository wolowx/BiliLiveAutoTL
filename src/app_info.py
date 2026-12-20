# -*- coding: utf-8 -*-
"""应用版本与发布页面信息。"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from pathlib import Path

from src.version import describe_version

APP_NAME = "BiliLiveAutoTL"
RELEASES_URL = "https://github.com/wolowx/BiliLiveAutoTL/releases"
LATEST_RELEASE_URL = (
    "https://github.com/wolowx/BiliLiveAutoTL/releases/latest"
)
UPDATE_TIMEOUT = 10.0


class UpdateCheckError(Exception):
    """检查项目新版本失败。"""


def read_version(base_dir: Path) -> str:
    """安装标记优先，其次 VERSION，最后回退到 git commit。"""
    base = Path(base_dir)
    try:
        data = json.loads(
            (base / "install.json").read_text(encoding="utf-8-sig")
        )
    except (OSError, ValueError):
        data = None
    if isinstance(data, dict):
        version = str(data.get("version") or "").strip()
        if version:
            return version
    try:
        version = (base / "VERSION").read_text(encoding="utf-8-sig").strip()
    except OSError:
        version = ""
    if version:
        return version
    return describe_version(base)


def version_label(base_dir: Path) -> str:
    return f"版本 {read_version(base_dir)}"


def parse_release_version(text: str) -> tuple[int, ...]:
    """解析发布标签里的数字版本：v1.0.5 / 1.0.5。"""
    raw = str(text or "").strip()
    if raw[:1] in ("v", "V"):
        raw = raw[1:]
    parts = raw.split(".")
    if not raw or not all(part.isdigit() for part in parts):
        raise ValueError(f"无法识别版本号: {text!r}")
    return tuple(int(part) for part in parts)


def compare_release_versions(left: str, right: str) -> int:
    """left 比 right：返回 -1 / 0 / 1，缺的段按 0 补齐。"""
    a = parse_release_version(left)
    b = parse_release_version(right)
    width = max(len(a), len(b))
    a = a + (0,) * (width - len(a))
    b = b + (0,) * (width - len(b))
    return (a > b) - (a < b)


def fetch_latest_release(timeout: float = UPDATE_TIMEOUT) -> dict:
    """通过 releases/latest 跳转地址获取最新正式版（不走 API 限额）。"""
    request = urllib.request.Request(
        LATEST_RELEASE_URL,
        headers={
            "Accept": "text/html",
            "User-Agent": APP_NAME,
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            final_url = response.geturl()
    except Exception as exc:
        detail = str(exc).strip() or exc.__class__.__name__
        raise UpdateCheckError(f"无法连接 GitHub：{detail}") from exc
    path = urllib.parse.urlparse(final_url).path
    marker = "/releases/tag/"
    if marker not in path:
        raise UpdateCheckError("GitHub 未返回最新版本标签")
    tag = urllib.parse.unquote(path.split(marker, 1)[1]).strip("/")
    if not tag:
        raise UpdateCheckError("GitHub 返回的更新信息缺少版本号")
    latest = tag[1:] if tag[:1] in ("v", "V") else tag
    try:
        parse_release_version(latest)
    except ValueError as exc:
        raise UpdateCheckError(f"无法识别最新版本号：{tag}") from exc
    return {
        "latest": latest,
        "tag": tag,
        "url": RELEASES_URL,
        "published_at": "",
    }


def check_for_update(
    current_version: str,
    *,
    timeout: float = UPDATE_TIMEOUT,
    fetcher=None,
) -> dict:
    """检查当前版本之后是否有更新的正式版。"""
    fetch = fetcher or fetch_latest_release
    release = fetch(timeout=timeout)
    current = str(current_version or "").strip()
    try:
        update_available = (
            compare_release_versions(release["latest"], current) > 0
        )
    except ValueError:
        update_available = True
    return {
        "current": current,
        "latest": release["latest"],
        "tag": release.get("tag") or f"v{release['latest']}",
        "update_available": update_available,
        "url": release.get("url") or RELEASES_URL,
    }
