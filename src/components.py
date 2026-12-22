# -*- coding: utf-8 -*-
"""组件管理器：版本比较、清单读取、ffmpeg 下载/安装。

大文件不放进 git，统一放在 data/runtime/ 下，由这里负责校验和切换。
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import logging
import re
import shutil
import threading
import time
import zipfile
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

    for key in ("url", "mirror", "version_url", "sha256_url"):
        if key in ffmpeg:
            ffmpeg[key] = _check_url(ffmpeg[key], f"ffmpeg.{key}")

    archive = str(ffmpeg.get("archive") or "").strip().lower()
    if archive and archive != "zip":
        raise ComponentError("ffmpeg.archive 只支持 zip")
    if archive:
        ffmpeg["archive"] = archive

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


def load_manifest_merged(path: Path, fallback_path: Path | None = None) -> dict:
    """读取组件清单；旧版清单缺少 ffmpeg 下载源时用模板补齐。"""
    data = load_manifest(path)
    if fallback_path is None:
        return data
    fallback = Path(fallback_path)
    try:
        if Path(path).resolve() == fallback.resolve() or not fallback.is_file():
            return data
    except OSError:
        if not fallback.is_file():
            return data
    try:
        defaults = load_manifest(fallback)
    except ComponentError:
        return data
    ffmpeg = data.get("ffmpeg")
    base = defaults.get("ffmpeg")
    if isinstance(ffmpeg, dict) and isinstance(base, dict):
        has_source = any(
            str(ffmpeg.get(key) or "").strip()
            for key in ("url", "mirror", "version_url")
        )
        if not has_source:
            for key, value in base.items():
                if key not in ffmpeg or ffmpeg[key] in (None, "", 0):
                    ffmpeg[key] = value
    return validate_manifest(data)


def _extract_latest_version(text: str) -> str:
    match = _VERSION_RE.search(str(text or ""))
    if match is None:
        raise ComponentError(f"无法识别 ffmpeg 最新版本: {text!r}")
    return match.group(1)


def _extract_sha256(text: str) -> str:
    match = re.search(r"[0-9a-fA-F]{64}", str(text or ""))
    if match is None:
        raise ComponentError("无法识别 ffmpeg 校验和")
    return match.group(0).lower()


def _format_download_url(template: str, version: str) -> str:
    return (
        str(template or "")
        .strip()
        .replace("{version}", version)
        .replace("{latest}", version)
    )


def check_ffmpeg_update(
    current_version: str,
    manifest: dict,
    *,
    client: httpx.Client | None = None,
    timeout: float = 10.0,
) -> dict:
    ffmpeg = manifest["ffmpeg"]
    manifest_latest = str(ffmpeg["latest"]).strip()
    latest = manifest_latest
    released = str(ffmpeg.get("released") or "")
    url = str(ffmpeg.get("url") or "")
    mirror_template = str(ffmpeg.get("mirror") or "")
    sha256 = str(ffmpeg.get("sha256") or "").strip()
    size = int(ffmpeg.get("size") or 0)
    archive = str(ffmpeg.get("archive") or "").strip().lower()
    version_url = str(ffmpeg.get("version_url") or "").strip()
    sha256_url = str(ffmpeg.get("sha256_url") or "").strip()

    if version_url or sha256_url:
        own_client = client is None
        if own_client:
            client = httpx.Client(
                timeout=httpx.Timeout(
                    timeout, connect=min(5.0, timeout)
                ),
                follow_redirects=True,
                trust_env=False,
            )
        try:
            if version_url:
                response = client.get(version_url)
                response.raise_for_status()
                latest = _extract_latest_version(response.text)
            if latest != manifest_latest:
                released = ""
                size = 0
            if sha256_url:
                response = client.get(sha256_url)
                response.raise_for_status()
                sha256 = _extract_sha256(response.text)
            elif latest != manifest_latest:
                sha256 = ""
        except httpx.HTTPError as exc:
            raise ComponentError(f"获取 ffmpeg 最新版本失败: {exc}") from exc
        finally:
            if own_client:
                client.close()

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
        "released": released,
        "url": url,
        "mirror": _format_download_url(mirror_template, latest),
        "sha256": sha256,
        "size": size,
        "archive": archive,
    }


_PARALLEL_MIN_BYTES = 8 * 1024 * 1024
_CHUNK_BYTES = 256 * 1024


def _content_length(response: httpx.Response) -> int | None:
    try:
        value = int(response.headers.get("content-length", "0"))
    except (TypeError, ValueError):
        return None
    return value or None


def _content_range_total(value: str | None) -> int | None:
    match = re.search(r"/(\d+)\s*$", str(value or ""))
    return int(match.group(1)) if match else None


def _probe_ranges(client: httpx.Client, url: str) -> tuple[bool, int | None]:
    with client.stream(
        "GET", url, headers={"Range": "bytes=0-0"}
    ) as response:
        if response.status_code == 206:
            total = _content_range_total(
                response.headers.get("content-range")
            )
            for _ in response.iter_bytes(1):
                break
            return True, total
        if response.status_code == 200:
            return False, _content_length(response)
        response.raise_for_status()
    return False, None


def _make_emit(progress, on_stats, total: int | None, started: float):
    last = [0.0]

    def emit(done: int, force: bool = False) -> None:
        if progress is not None:
            progress(done)
        if on_stats is None:
            return
        now = time.monotonic()
        if not force and now - last[0] < 0.5:
            return
        last[0] = now
        elapsed = max(0.0, now - started)
        speed = done / elapsed if elapsed > 0 else 0.0
        remaining = max(0, int(total or 0) - done)
        eta = remaining / speed if speed > 0 and total else 0.0
        on_stats(done, int(total or 0), speed, eta)

    return emit


def _download_stream(
    client: httpx.Client,
    url: str,
    part: Path,
    total: int | None,
    *,
    resume: bool,
    emit,
) -> int:
    existing = part.stat().st_size if resume and part.is_file() else 0
    if total is not None and existing > total:
        part.unlink(missing_ok=True)
        existing = 0
    headers = {}
    mode = "wb"
    if existing:
        headers["Range"] = f"bytes={existing}-"
        mode = "ab"
    with client.stream("GET", url, headers=headers) as response:
        if (
            response.status_code == 416
            and total is not None
            and existing == total
        ):
            emit(existing, force=True)
            return existing
        if response.status_code == 206:
            mode = "ab" if existing else "wb"
        elif response.status_code == 200:
            mode = "wb"
            existing = 0
        else:
            response.raise_for_status()
        with part.open(mode) as handle:
            for chunk in response.iter_bytes(_CHUNK_BYTES):
                if not chunk:
                    continue
                handle.write(chunk)
                existing += len(chunk)
                emit(existing)
    emit(existing, force=True)
    return existing


def _download_parallel(
    client: httpx.Client,
    url: str,
    part: Path,
    total: int,
    connections: int,
    *,
    emit,
) -> int:
    count = max(1, min(8, int(connections)))
    base = total // count
    ranges: list[tuple[int, int, int]] = []
    for index in range(count):
        start = index * base
        end = total - 1 if index == count - 1 else start + base - 1
        if start <= end:
            ranges.append((index, start, end))
    parts = [part.with_name(part.name + f".{index}") for index, _, _ in ranges]
    for item in parts:
        item.unlink(missing_ok=True)

    lock = threading.Lock()
    done = [0]

    def worker(index: int, start: int, end: int) -> None:
        target = part.with_name(part.name + f".{index}")
        with client.stream(
            "GET", url, headers={"Range": f"bytes={start}-{end}"}
        ) as response:
            if response.status_code != 206:
                response.raise_for_status()
                raise ComponentError("服务器不支持分段下载")
            with target.open("wb") as handle:
                for chunk in response.iter_bytes(_CHUNK_BYTES):
                    if not chunk:
                        continue
                    handle.write(chunk)
                    with lock:
                        done[0] += len(chunk)
                        emit(done[0])

    try:
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=len(ranges)
        ) as pool:
            futures = [pool.submit(worker, *item) for item in ranges]
            for future in futures:
                future.result()
        with part.open("wb") as output:
            for item in parts:
                with item.open("rb") as source:
                    shutil.copyfileobj(source, output)
    finally:
        for item in parts:
            item.unlink(missing_ok=True)
    emit(done[0], force=True)
    return done[0]


def format_download_stats(
    done: int, total: int, speed: float, eta: float
) -> str:
    """人类可读的下载进度，供 CLI 每秒打印一次。"""
    done_mb = done / (1024 * 1024)
    speed_mb = speed / (1024 * 1024)
    if total:
        total_mb = total / (1024 * 1024)
        return (
            f"已下载 {done_mb:.1f}/{total_mb:.1f} MB，"
            f"{speed_mb:.2f} MB/s，剩余 {eta:.0f} 秒"
        )
    return f"已下载 {done_mb:.1f} MB，{speed_mb:.2f} MB/s"


def _hash_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def download_to_file(
    url: str,
    dest: Path,
    *,
    expected_sha256: str = "",
    expected_size: int | None = None,
    client: httpx.Client | None = None,
    progress=None,
    mirrors=None,
    connections: int = 4,
    resume: bool = True,
    on_stats=None,
) -> Path:
    """下载到 dest；支持镜像回退、断点续传、多连接和速度统计。"""
    url = _check_url(url, "下载地址")
    if not url:
        raise ComponentError("下载地址为空")
    if isinstance(mirrors, str):
        mirrors = [mirrors]
    candidates = [url] + [item for item in (mirrors or []) if item]
    candidates = list(dict.fromkeys(candidates))
    connections = max(1, min(8, int(connections)))
    expected_size = (
        int(expected_size)
        if isinstance(expected_size, int) and expected_size > 0
        else None
    )

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    marker = part.with_name(part.name + ".url")

    def cleanup() -> None:
        part.unlink(missing_ok=True)
        marker.unlink(missing_ok=True)
        for item in dest.parent.glob(part.name + ".*"):
            item.unlink(missing_ok=True)

    own_client = client is None
    if own_client:
        client = httpx.Client(
            timeout=httpx.Timeout(60.0, connect=15.0),
            follow_redirects=True,
            trust_env=False,
        )

    last_error: Exception | None = None
    try:
        for candidate in candidates:
            if part.exists():
                same_source = (
                    marker.is_file()
                    and marker.read_text(encoding="utf-8").strip()
                    == candidate
                )
                if not resume or not same_source:
                    cleanup()
            if not resume:
                cleanup()
            marker.write_text(candidate, encoding="utf-8")
            started = time.monotonic()
            try:
                total = expected_size
                supports_ranges = False
                if connections > 1 or total is None:
                    supports_ranges, probed_total = _probe_ranges(
                        client, candidate
                    )
                    if total is None:
                        total = probed_total
                emit = _make_emit(progress, on_stats, total, started)
                if (
                    supports_ranges
                    and connections > 1
                    and total is not None
                    and total >= _PARALLEL_MIN_BYTES
                ):
                    _download_parallel(
                        client,
                        candidate,
                        part,
                        total,
                        connections,
                        emit=emit,
                    )
                else:
                    _download_stream(
                        client,
                        candidate,
                        part,
                        total,
                        resume=resume,
                        emit=emit,
                    )
            except Exception as exc:
                last_error = exc
                cleanup()
                continue

            actual_size = part.stat().st_size if part.is_file() else 0
            if expected_size is not None and actual_size != expected_size:
                last_error = ComponentError(
                    f"文件大小不符：期望 {expected_size} 字节，实际 {actual_size} 字节"
                )
                cleanup()
                continue
            expected = str(expected_sha256 or "").strip().lower()
            if expected:
                actual = _hash_file(part)
                if actual != expected:
                    last_error = ComponentError(
                        f"SHA256 校验失败：期望 {expected}，实际 {actual}"
                    )
                    cleanup()
                    continue
            part.replace(dest)
            marker.unlink(missing_ok=True)
            return dest
    finally:
        if own_client:
            client.close()

    raise ComponentError(f"下载失败: {last_error}")


def extract_ffmpeg_executable(archive: Path, dest: Path) -> Path:
    """从 zip 包里取出 bin/ffmpeg.exe 写到 dest。"""
    archive = Path(archive)
    dest = Path(dest)
    if not archive.is_file():
        raise ComponentError(f"找不到压缩包: {archive}")
    try:
        with zipfile.ZipFile(archive) as bundle:
            names = [
                name
                for name in bundle.namelist()
                if not name.endswith("/")
            ]
            bin_matches = [
                name
                for name in names
                if name.replace("\\", "/").lower().endswith("/bin/ffmpeg.exe")
            ]
            any_matches = [
                name
                for name in names
                if name.replace("\\", "/").lower() == "ffmpeg.exe"
                or name.replace("\\", "/").lower().endswith("/ffmpeg.exe")
            ]
            candidates = bin_matches or any_matches
            if not candidates:
                raise ComponentError("压缩包里找不到 ffmpeg.exe")
            member = min(candidates, key=len)
            dest.parent.mkdir(parents=True, exist_ok=True)
            temp = dest.with_name(dest.name + ".part")
            try:
                with bundle.open(member) as source, temp.open("wb") as target:
                    shutil.copyfileobj(source, target)
                temp.replace(dest)
            except Exception:
                temp.unlink(missing_ok=True)
                raise
    except zipfile.BadZipFile as exc:
        raise ComponentError(f"ffmpeg 压缩包损坏: {exc}") from exc
    except OSError as exc:
        raise ComponentError(f"解压 ffmpeg 失败: {exc}") from exc
    return dest


def _read_current_record(root: Path) -> dict | None:
    path = root / "current.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _resolve_record_path(root: Path, record) -> str | None:
    if not isinstance(record, dict):
        return None
    value = record.get("path")
    if not isinstance(value, str) or not value:
        return None
    path = Path(value)
    if not path.is_absolute():
        path = root / path
    if path.is_file():
        return str(path.resolve())
    return None


def _relative_record(root: Path, record: dict, version: str) -> dict | None:
    resolved = _resolve_record_path(root, record)
    if not resolved:
        return None
    relative = record.get("path")
    try:
        relative = Path(resolved).relative_to(root.resolve()).as_posix()
    except ValueError:
        if not isinstance(relative, str) or not relative:
            return None
    result = {"version": version, "path": relative}
    if record.get("installed_at"):
        result["installed_at"] = str(record["installed_at"])
    return result


def _previous_record_for_install(
    root: Path, existing: dict | None, new_version: str
) -> dict | None:
    """计算升级后要保留的唯一旧版本记录。"""
    if not isinstance(existing, dict):
        return None
    old_version = str(existing.get("version") or "").strip()
    if old_version and old_version != new_version:
        previous = _relative_record(root, existing, old_version)
        if previous is not None:
            return previous
    # 重新安装同一版本时沿用原来的备用版本。
    old_previous = existing.get("previous")
    if isinstance(old_previous, dict):
        version = str(old_previous.get("version") or "").strip()
        if version and version != new_version:
            return _relative_record(root, old_previous, version)
    return None


def _prune_ffmpeg_versions(root: Path, keep: set[str]) -> None:
    """只保留当前版本和上一个版本，删除更早的托管版本目录。"""
    base = root / "ffmpeg"
    try:
        entries = list(base.iterdir())
    except OSError:
        return
    for entry in entries:
        if entry.name in keep:
            continue
        if not _VERSION_RE.fullmatch(entry.name):
            continue
        try:
            if entry.is_dir():
                shutil.rmtree(entry)
            else:
                entry.unlink()
        except OSError as exc:
            log.warning("清理旧版 ffmpeg 失败 %s: %s", entry, exc)


def install_ffmpeg(
    source: Path,
    version: str,
    runtime_root: Path | None = None,
    *,
    verify=None,
) -> Path:
    """把下载好的 ffmpeg 放进 data/runtime/ffmpeg/<version>/ 并切换 current。

    更新成功时保留被替换的上一个版本作为备用，只保留这一个旧版本。
    下载或安装校验失败时不修改 current.json，继续使用当前版本。
    """
    source = Path(source)
    if not source.is_file():
        raise ComponentError(f"找不到 ffmpeg 文件: {source}")

    version_tuple = parse_version(version)
    canonical = ".".join(str(part) for part in version_tuple)
    root = Path(runtime_root or DEFAULT_RUNTIME_ROOT)
    existing = _read_current_record(root)
    previous = _previous_record_for_install(root, existing, canonical)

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
            try:
                target_dir.rmdir()
            except OSError:
                pass
            raise ComponentError(f"ffmpeg 校验失败: {exc}") from exc
        if reported_tuple[: len(version_tuple)] != version_tuple:
            temp.unlink(missing_ok=True)
            try:
                target_dir.rmdir()
            except OSError:
                pass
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
    if previous is not None:
        current["previous"] = previous
    current_path = root / "current.json"
    temp_current = root / "current.json.part"
    temp_current.write_text(
        json.dumps(current, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temp_current.replace(current_path)
    keep = {canonical}
    if previous is not None:
        keep.add(str(previous["version"]))
    _prune_ffmpeg_versions(root, keep)
    log.info("ffmpeg 已安装：%s", target)
    return target


def managed_ffmpeg(runtime_root: Path | None = None) -> str | None:
    """返回当前 ffmpeg；当前版本文件失效时回退到保留的上一个版本。"""
    root = Path(runtime_root or DEFAULT_RUNTIME_ROOT)
    data = _read_current_record(root)
    if data is None:
        return None
    current = _resolve_record_path(root, data)
    if current:
        return current
    previous = data.get("previous")
    if isinstance(previous, dict):
        return _resolve_record_path(root, previous)
    return None
