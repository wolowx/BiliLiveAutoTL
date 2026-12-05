# -*- coding: utf-8 -*-
"""组件管理器：版本比较、清单读取、ffmpeg 下载/安装。

大文件不放进 git，统一放在 data/runtime/ 下，由这里负责校验和切换。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
from datetime import datetime
from pathlib import Path

import httpx

log = logging.getLogger("autotl.components")

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RUNTIME_ROOT = ROOT / "data" / "runtime"

_VERSION_RE = re.compile(r"(\d+(?:\.\d+)+)")
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


class ComponentError(Exception):
    pass


def parse_version(text: str) -> tuple[int, ...]:
    """从 "ffmpeg version 9.0.2-..." 里取出 (9, 0, 2)。"""
    match = _VERSION_RE.search(str(text or ""))
    if match is None:
        raise ComponentError(f"无法识别版本号: {text!r}")
    return tuple(int(part) for part in match.group(1).split("."))


def compare_versions(left: str, right: str) -> int:
    """left 比 right：返回 -1 / 0 / 1，缺的段按 0 补齐。"""
    a = parse_version(left)
    b = parse_version(right)
    width = max(len(a), len(b))
    a = a + (0,) * (width - len(a))
    b = b + (0,) * (width - len(b))
    return (a > b) - (a < b)


def _check_url(value: str, field: str) -> str:
    text = str(value or "").strip()
    if text and not text.startswith(("http://", "https://")):
        raise ComponentError(f"{field} 必须以 http:// 或 https:// 开头")
    return text


def validate_manifest(data: dict) -> dict:
    if not isinstance(data, dict):
        raise ComponentError("组件清单格式错误")
    ffmpeg = data.get("ffmpeg")
    if not isinstance(ffmpeg, dict):
        raise ComponentError("组件清单缺少 ffmpeg")
    latest = str(ffmpeg.get("latest") or "").strip()
    if not latest:
        raise ComponentError("组件清单缺少 ffmpeg.latest")
    parse_version(latest)

    for key in ("url", "mirror"):
        if key in ffmpeg:
            ffmpeg[key] = _check_url(ffmpeg[key], f"ffmpeg.{key}")

    sha256 = str(ffmpeg.get("sha256") or "").strip()
    if sha256 and not _SHA256_RE.match(sha256):
        raise ComponentError("ffmpeg.sha256 必须是 64 位十六进制")

    size = ffmpeg.get("size", 0)
    if isinstance(size, bool) or not isinstance(size, int) or size < 0:
        raise ComponentError("ffmpeg.size 必须是非负整数")

    for name in ("python", "ollama"):
        _validate_optional_component(data, name)

    return data


def _validate_optional_component(data: dict, name: str) -> None:
    component = data.get(name)
    if component is None:
        return
    if not isinstance(component, dict):
        raise ComponentError(f"组件清单的 {name} 必须是对象")
    latest = str(component.get("latest") or "").strip()
    if not latest:
        raise ComponentError(f"组件清单缺少 {name}.latest")
    parse_version(latest)
    for key in ("url", "mirror"):
        if key in component:
            component[key] = _check_url(component[key], f"{name}.{key}")
    sha256 = str(component.get("sha256") or "").strip()
    if sha256 and not _SHA256_RE.match(sha256):
        raise ComponentError(f"{name}.sha256 必须是 64 位十六进制")
    size = component.get("size", 0)
    if isinstance(size, bool) or not isinstance(size, int) or size < 0:
        raise ComponentError(f"{name}.size 必须是非负整数")


def load_manifest(path: Path) -> dict:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ComponentError(f"找不到组件清单: {path}") from exc
    except (OSError, ValueError) as exc:
        raise ComponentError(f"读取组件清单失败: {exc}") from exc
    return validate_manifest(raw)


def check_ffmpeg_update(current_version: str, manifest: dict) -> dict:
    ffmpeg = manifest["ffmpeg"]
    latest = str(ffmpeg["latest"])
    current = str(current_version or "").strip()
    if current:
        try:
            update_available = compare_versions(latest, current) > 0
        except ComponentError:
            update_available = True
    else:
        update_available = True
    return {
        "current": current,
        "latest": latest,
        "update_available": update_available,
        "released": str(ffmpeg.get("released") or ""),
        "url": str(ffmpeg.get("url") or ""),
        "mirror": str(ffmpeg.get("mirror") or ""),
        "sha256": str(ffmpeg.get("sha256") or ""),
        "size": int(ffmpeg.get("size") or 0),
    }


def download_to_file(
    url: str,
    dest: Path,
    *,
    expected_sha256: str = "",
    expected_size: int | None = None,
    client: httpx.Client | None = None,
    progress=None,
) -> Path:
    """下载到 dest；校验失败会删除临时文件并抛 ComponentError。"""
    url = _check_url(url, "下载地址")
    if not url:
        raise ComponentError("下载地址为空")

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    hasher = hashlib.sha256()
    total = 0

    own_client = client is None
    if own_client:
        client = httpx.Client(
            timeout=httpx.Timeout(60.0, connect=30.0),
            follow_redirects=True,
            trust_env=False,
        )
    try:
        with client.stream("GET", url) as response:
            response.raise_for_status()
            with part.open("wb") as handle:
                for chunk in response.iter_bytes(256 * 1024):
                    if not chunk:
                        continue
                    handle.write(chunk)
                    hasher.update(chunk)
                    total += len(chunk)
                    if progress is not None:
                        progress(total)
    except Exception as exc:
        part.unlink(missing_ok=True)
        if isinstance(exc, ComponentError):
            raise
        raise ComponentError(f"下载失败: {exc}") from exc
    finally:
        if own_client:
            client.close()

    if expected_size is not None and total != expected_size:
        part.unlink(missing_ok=True)
        raise ComponentError(
            f"文件大小不符：期望 {expected_size} 字节，实际 {total} 字节"
        )

    expected_sha256 = str(expected_sha256 or "").strip().lower()
    if expected_sha256:
        actual = hasher.hexdigest()
        if actual != expected_sha256:
            part.unlink(missing_ok=True)
            raise ComponentError(
                f"SHA256 校验失败：期望 {expected_sha256}，实际 {actual}"
            )

    part.replace(dest)
    return dest


def install_ffmpeg(
    source: Path,
    version: str,
    runtime_root: Path | None = None,
    *,
    verify=None,
) -> Path:
    """把下载好的 ffmpeg 放进 data/runtime/ffmpeg/<version>/ 并切换 current。"""
    source = Path(source)
    if not source.is_file():
        raise ComponentError(f"找不到 ffmpeg 文件: {source}")

    version_tuple = parse_version(version)
    canonical = ".".join(str(part) for part in version_tuple)
    root = Path(runtime_root or DEFAULT_RUNTIME_ROOT)
    target_dir = root / "ffmpeg" / canonical
    target = target_dir / "ffmpeg.exe"
    target_dir.mkdir(parents=True, exist_ok=True)

    temp = target_dir / "ffmpeg.exe.part"
    shutil.copy2(source, temp)

    if verify is not None:
        try:
            reported = verify(str(temp))
            reported_tuple = parse_version(reported)
        except Exception as exc:
            temp.unlink(missing_ok=True)
            raise ComponentError(f"ffmpeg 校验失败: {exc}") from exc
        if reported_tuple[: len(version_tuple)] != version_tuple:
            temp.unlink(missing_ok=True)
            raise ComponentError(
                f"ffmpeg 版本不符：期望 {canonical}，实际 {reported}"
            )

    temp.replace(target)

    relative = target.relative_to(root).as_posix()
    current = {
        "version": canonical,
        "path": relative,
        "installed_at": datetime.now().isoformat(timespec="seconds"),
    }
    current_path = root / "current.json"
    temp_current = root / "current.json.part"
    temp_current.write_text(
        json.dumps(current, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temp_current.replace(current_path)
    log.info("ffmpeg 已安装：%s", target)
    return target


def managed_ffmpeg(runtime_root: Path | None = None) -> str | None:
    """返回 data/runtime/current.json 指向的 ffmpeg；没有或失效返回 None。"""
    root = Path(runtime_root or DEFAULT_RUNTIME_ROOT)
    current_path = root / "current.json"
    try:
        data = json.loads(current_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    value = data.get("path")
    if not isinstance(value, str) or not value:
        return None
    path = Path(value)
    if not path.is_absolute():
        path = root / path
    if path.is_file():
        return str(path.resolve())
    return None
