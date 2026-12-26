# -*- coding: utf-8 -*-
"""千问本地模型 Qwen4-35B-A3B（Strata）一键下载、配置与删除。

下载内容：
  * Strata 控制端（自带 Python 3.12）
  * Strata CUDA12 引擎
  * Qwen4-35B-A3B UD-IQ4_XS 两个 GGUF 分片（约 32GB）

下载完成后在本机转换为 Strata 可用的 trunk + pack，写入 config.json 的
``strata`` 段，并在翻译方案里新增/激活 ``Qwen4-35B-A3B（本地）``。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from src.model_schemes import (
    SchemeError,
    ensure_scheme_store,
    load_scheme_store,
    normalize_scheme,
    save_scheme_store,
)
from src.ollama_setup import hardware_info
from src.secret_store import write_scheme_key
from src.settings_store import SettingsError, read_ini, update_ini
from src.win_process import terminate_processes_under

QWEN4_NAME = "Qwen4-35B-A3B"
QWEN4_SCHEME_ID = "qwen4-local"
QWEN4_SCHEME_NAME = "Qwen4-35B-A3B（本地）"
QWEN4_MODEL_ID = "qwen4-35b-a3b-ud-iq4_xs"
QWEN4_API_BASE = "http://127.0.0.1:18080/v1"
QWEN4_HOST = "127.0.0.1"
QWEN4_PORT = 18080

QWEN4_MIN_RAM_GB = 32.0
QWEN4_RAM_TOLERANCE_GB = 1.0
QWEN4_MIN_VRAM_GB = 8.0
QWEN4_REQUIRED_FREE_BYTES = 56 * 1024 ** 3
_QWEN4_BUFFER_BYTES = 512 * 1024 ** 2

STRATA_RELEASE = "v0.2.26"
STRATA_CONTROL_URL = (
    "https://github.com/Niko1221/Strata/releases/download/"
    f"{STRATA_RELEASE}/strata-control-0.1.74.1-windows-x86_64.zip"
)
STRATA_ENGINE_URL = (
    "https://github.com/Niko1221/Strata/releases/download/"
    f"{STRATA_RELEASE}/strata-q4-lite-0.1.74-windows-x86_64-cuda-cuda12.tar.gz"
)
GITHUB_MIRRORS = ("https://gh-proxy.com/", "https://ghfast.top/")

MODELSCOPE_REPO = "unsloth/Qwen4-35B-A3B-GGUF"
MODEL_REVISION = "master"
MODEL_FOLDER = "UD-IQ4_XS"
MODEL_SHARDS = (
    ("Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf", 20516282464),
    ("Qwen4-35B-A3B-UD-IQ4_XS-00002-of-00002.gguf", 11520258240),
)
TRUNK_SIZE = 19922402432
PACK_DENSE_SIZE = 809652736
CONTROL_ZIP_SIZE = 63272204
ENGINE_TAR_SIZE = 966723948


class Qwen4SetupError(Exception):
    """千问本地模型安装/删除失败；message 可直接展示给用户。"""


def _mirror_urls(url: str) -> list[str]:
    return [prefix + url for prefix in GITHUB_MIRRORS]


def _modelscope_url(filename: str) -> str:
    file_path = f"{MODEL_FOLDER}/{filename}"
    return (
        "https://modelscope.cn/api/v1/models/"
        f"{MODELSCOPE_REPO}/repo?Revision={quote(MODEL_REVISION, safe='')}"
        f"&FilePath={quote(file_path, safe='')}"
    )


def qwen4_layout(install_dir: Path | str) -> dict[str, Path]:
    root = Path(install_dir).resolve()
    strata_root = root / "strata"
    control = strata_root / "control"
    engine = strata_root / "engine"
    work = root / "work"
    pack = work / "pack-UD-IQ4_XS"
    model = root / "model"
    profile = root / "profile"
    return {
        "root": root,
        "strata": strata_root,
        "control": control,
        "engine": engine,
        "python": control / "python" / "python.exe",
        "script": control / "strata.py",
        "engine_exe": engine / "strata.exe",
        "model": model,
        "shard1": model / MODEL_SHARDS[0][0],
        "shard2": model / MODEL_SHARDS[1][0],
        "work": work,
        "trunk": work / "qwen4-trunk40.gguf",
        "pack": pack,
        "pack_dense": pack / "dense.bin",
        "tokenizer": pack / "tokenizer",
        "expert_profile": work / "expert-profile-40x256.bin",
        "profile_json": work / "strata-qwen4.json",
        "engine_log": work / "engine.log",
        "runtime_log": work / "server_runtime.log",
        "serve_log": work / "serve.log",
        "appdata": profile / "AppData" / "Roaming",
        "localappdata": profile / "AppData" / "Local",
        "data_dir": root / "data",
        "downloads": root / "downloads",
        "control_zip": root / "downloads" / "strata-control.zip",
        "engine_tar": root / "downloads" / "q4lite-cuda12.tar.gz",
        "marker": root / "qwen4-install.json",
    }


def default_install_dir(base_dir: Path | str) -> Path:
    return Path(base_dir) / "data" / "qwen4"


def _file_size(path: Path) -> int:
    try:
        return path.stat().st_size if path.is_file() else 0
    except OSError:
        return 0


def directory_size(path: Path) -> int:
    total = 0
    target = Path(path)
    if not target.exists():
        return 0
    if target.is_file():
        return _file_size(target)
    for item in target.rglob("*"):
        try:
            if item.is_file():
                total += item.stat().st_size
        except OSError:
            continue
    return total


def missing_qwen4_files(install_dir: Path | str) -> list[str]:
    layout = qwen4_layout(install_dir)
    missing: list[str] = []
    for key in ("python", "script", "engine_exe"):
        if not layout[key].is_file():
            missing.append(str(layout[key]))
    for key, (_, expected) in zip(("shard1", "shard2"), MODEL_SHARDS):
        if _file_size(layout[key]) != expected:
            missing.append(str(layout[key]))
    if _file_size(layout["trunk"]) != TRUNK_SIZE:
        missing.append(str(layout["trunk"]))
    if not layout["pack_dense"].is_file():
        missing.append(str(layout["pack_dense"]))
    if not (layout["tokenizer"] / "tokenizer.json").is_file():
        missing.append(str(layout["tokenizer"] / "tokenizer.json"))
    if not layout["expert_profile"].is_file():
        missing.append(str(layout["expert_profile"]))
    if not layout["profile_json"].is_file():
        missing.append(str(layout["profile_json"]))
    return missing


def qwen4_installed(install_dir: Path | str | None) -> bool:
    if not install_dir:
        return False
    try:
        return not missing_qwen4_files(install_dir)
    except OSError:
        return False


def _read_config(base_dir: Path) -> dict:
    for name in ("config.json", "config.example.json"):
        path = Path(base_dir) / name
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                return {}
            return data if isinstance(data, dict) else {}
    return {}


def qwen4_install_dir_from_cfg(
    cfg: dict | None, base_dir: Path | str
) -> Path | None:
    strata = (cfg or {}).get("strata")
    if not isinstance(strata, dict):
        return default_install_dir(base_dir)
    raw_dir = str(strata.get("install_dir") or "").strip()
    if raw_dir:
        return Path(raw_dir)
    profile = str(strata.get("profile") or "").strip()
    if profile:
        path = Path(profile)
        if path.parent.name.lower() == "work":
            return path.parent.parent
    python = str(strata.get("python") or "").strip()
    if python:
        parts = Path(python).parts
        for index, part in enumerate(parts):
            if part.lower() == "strata":
                return Path(*parts[:index]) if index else None
    return default_install_dir(base_dir)


def check_qwen4_hardware(
    base_dir: Path | str | None = None, *, hardware: dict | None = None
) -> dict:
    info = hardware if hardware is not None else hardware_info(base_dir)
    problems: list[str] = []
    gpus = info.get("gpus") or []
    vram = float(info.get("vram_gb") or 0)
    ram = float(info.get("ram_gb") or 0)
    if not gpus:
        problems.append("未检测到 NVIDIA 显卡（需要 8GB 显存及以上）")
    elif vram + 0.05 < QWEN4_MIN_VRAM_GB:
        problems.append(
            f"显存不足：需要 8GB 及以上，当前约 {vram:.1f}GB"
        )
    # Windows 报告的总物理内存通常会因硬件保留略低于标称值（32GB 机器约 31.2GB）。
    if ram + QWEN4_RAM_TOLERANCE_GB < QWEN4_MIN_RAM_GB:
        problems.append(f"内存不足：需要 32GB 及以上，当前约 {ram:.1f}GB")
    return {"ok": not problems, "problems": problems, "hardware": info}


def _windows_fixed_drives() -> list[str]:
    if os.name != "nt":
        return []
    import ctypes

    kernel32 = ctypes.windll.kernel32
    try:
        mask = kernel32.GetLogicalDrives()
    except Exception:
        return []
    drives: list[str] = []
    for index in range(26):
        if not (mask & (1 << index)):
            continue
        root = f"{chr(65 + index)}:\\"
        try:
            if kernel32.GetDriveTypeW(root) == 3:  # DRIVE_FIXED
                drives.append(root)
        except Exception:
            continue
    return drives


def _free_bytes(path: Path, disk_usage=shutil.disk_usage) -> int:
    probe = Path(path)
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    try:
        return int(disk_usage(probe).free)
    except OSError:
        return 0


def choose_qwen4_install_dir(
    base_dir: Path | str,
    *,
    required_bytes: int = QWEN4_REQUIRED_FREE_BYTES,
    disk_usage=shutil.disk_usage,
    drives: list[str] | None = None,
) -> dict:
    """优先项目所在盘；空间不足时自动改选剩余空间最大的其他固定磁盘。"""
    base = Path(base_dir)
    default = default_install_dir(base)

    def needed_for(path: Path) -> int:
        # 已有部分下载文件时只要求剩余下载/转换所需空间，避免断点续传被换盘。
        try:
            has_files = path.is_dir() and any(path.iterdir())
        except OSError:
            has_files = False
        if has_files:
            return estimated_missing_bytes(path)
        return required_bytes

    default_free = _free_bytes(base, disk_usage)
    if default_free >= needed_for(default):
        return {
            "ok": True,
            "path": default,
            "free_bytes": default_free,
            "fallback": False,
            "drives": [],
        }

    base_drive = str(Path(base.resolve()).anchor).lower()
    drive_list = _windows_fixed_drives() if drives is None else list(drives)
    options: list[tuple[int, str, Path]] = []
    details: list[dict] = []
    for drive in drive_list:
        if str(Path(drive).anchor).lower() == base_drive:
            continue
        root = Path(drive)
        free = _free_bytes(root, disk_usage)
        details.append({"drive": str(root), "free_bytes": free})
        candidate = root / "BiliLiveAutoTL-Qwen4"
        if free >= needed_for(candidate):
            options.append((free, str(root), candidate))
    if options:
        options.sort(reverse=True, key=lambda item: item[0])
        free, _drive, path = options[0]
        return {
            "ok": True,
            "path": path,
            "free_bytes": free,
            "fallback": True,
            "drives": details,
        }
    return {
        "ok": False,
        "path": default,
        "free_bytes": default_free,
        "fallback": False,
        "drives": details,
    }


def estimated_missing_bytes(install_dir: Path | str) -> int:
    layout = qwen4_layout(install_dir)
    need = 0
    if not layout["script"].is_file() or not layout["python"].is_file():
        need += CONTROL_ZIP_SIZE + 200 * 1024 ** 2
    if not layout["engine_exe"].is_file():
        need += ENGINE_TAR_SIZE + 2600 * 1024 ** 2
    for key, (_, expected) in zip(("shard1", "shard2"), MODEL_SHARDS):
        existing = _file_size(layout[key])
        part = layout[key].with_name(layout[key].name + ".part")
        existing = max(existing, _file_size(part))
        need += max(0, expected - existing)
    if _file_size(layout["trunk"]) != TRUNK_SIZE:
        need += TRUNK_SIZE
    if not layout["pack_dense"].is_file():
        need += PACK_DENSE_SIZE + 200 * 1024 ** 2
    if need:
        need += _QWEN4_BUFFER_BYTES
    return need


def _format_progress(done, total, speed, eta) -> str:
    done_mb = done / (1024 * 1024)
    speed_mb = speed / (1024 * 1024)
    if total:
        total_mb = total / (1024 * 1024)
        percent = done * 100.0 / total if total else 0.0
        return (
            f"{percent:5.1f}%  {done_mb:.1f}/{total_mb:.1f} MB，"
            f"{speed_mb:.2f} MB/s，剩余 {eta:.0f} 秒"
        )
    return f"已下载 {done_mb:.1f} MB，{speed_mb:.2f} MB/s"


def download_resumable(
    url: str,
    dest: Path | str,
    *,
    expected_size: int | None = None,
    mirrors: tuple[str, ...] | list[str] = (),
    on_stats=None,
    log=None,
    retries: int = 8,
    timeout: float = 60.0,
) -> Path:
    """支持断点续传和镜像回退；失败保留 .part 供下次继续。"""
    import httpx

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file():
        size = dest.stat().st_size
        if expected_size is None or size == expected_size:
            if log is not None:
                log(f"已存在，跳过：{dest.name}")
            return dest
        dest.unlink(missing_ok=True)

    part = dest.with_name(dest.name + ".part")
    if (
        expected_size is not None
        and part.is_file()
        and part.stat().st_size > expected_size
    ):
        part.unlink(missing_ok=True)
    candidates = list(dict.fromkeys([url] + list(mirrors or ())))
    last_error: Exception | None = None
    attempts = max(1, int(retries))
    for attempt in range(attempts):
        for candidate in candidates:
            existing = _file_size(part)
            if expected_size is not None and existing == expected_size:
                part.replace(dest)
                return dest
            headers = {"Range": f"bytes={existing}-"} if existing else {}
            base_done = existing
            started = time.monotonic()
            last_emit = [0.0]
            try:
                with httpx.Client(
                    timeout=httpx.Timeout(timeout, connect=15.0),
                    follow_redirects=True,
                    trust_env=False,
                ) as client:
                    with client.stream(
                        "GET", candidate, headers=headers
                    ) as response:
                        if response.status_code == 416 and existing:
                            response.raise_for_status()
                        if response.status_code == 206:
                            mode = "ab"
                        elif response.status_code == 200:
                            mode = "wb"
                            existing = 0
                            base_done = 0
                            started = time.monotonic()
                        else:
                            response.raise_for_status()
                        with part.open(mode) as handle:
                            for chunk in response.iter_bytes(256 * 1024):
                                if not chunk:
                                    continue
                                handle.write(chunk)
                                existing += len(chunk)
                                if on_stats is None:
                                    continue
                                now = time.monotonic()
                                if now - last_emit[0] < 0.5:
                                    continue
                                last_emit[0] = now
                                elapsed = max(0.0, now - started)
                                speed = (
                                    (existing - base_done) / elapsed
                                    if elapsed > 0
                                    else 0.0
                                )
                                total = expected_size or 0
                                remaining = max(0, total - existing)
                                eta = (
                                    remaining / speed
                                    if speed > 0 and total
                                    else 0.0
                                )
                                on_stats(existing, total, speed, eta)
                actual = _file_size(part)
                if expected_size is not None and actual != expected_size:
                    last_error = Qwen4SetupError(
                        f"文件大小不符：期望 {expected_size} 字节，实际 {actual} 字节"
                    )
                    continue
                if on_stats is not None:
                    on_stats(actual, expected_size or actual, 0.0, 0.0)
                    if log is not None:
                        log("")
                part.replace(dest)
                return dest
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                continue
        if attempt < attempts - 1:
            time.sleep(min(2 ** attempt, 10))
    raise Qwen4SetupError(f"下载失败：{dest.name}（{last_error}）")


def _safe_member_name(name: str) -> bool:
    text = str(name).replace("\\", "/")
    if text.startswith("/"):
        return False
    parts = PurePosixPath(text).parts
    return ".." not in parts


def _extract_zip(archive: Path, target: Path) -> None:
    staging = target.with_name(target.name + ".extracting")
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(archive) as bundle:
            for member in bundle.infolist():
                if not _safe_member_name(member.filename):
                    raise Qwen4SetupError(
                        f"压缩包里有不安全路径：{member.filename}"
                    )
            bundle.extractall(staging)
        if target.exists():
            shutil.rmtree(target)
        staging.replace(target)
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def _extract_tar(archive: Path, target: Path) -> None:
    staging = target.with_name(target.name + ".extracting")
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True, exist_ok=True)
    try:
        with tarfile.open(archive, "r:gz") as bundle:
            for member in bundle.getmembers():
                if not _safe_member_name(member.name):
                    raise Qwen4SetupError(
                        f"压缩包里有不安全路径：{member.name}"
                    )
            try:
                bundle.extractall(staging, filter="data")
            except TypeError:
                bundle.extractall(staging)
        if target.exists():
            shutil.rmtree(target)
        staging.replace(target)
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def _tool_env(layout: dict[str, Path]) -> dict:
    env = os.environ.copy()
    env.update(
        {
            "APPDATA": str(layout["appdata"]),
            "LOCALAPPDATA": str(layout["localappdata"]),
            "STRATA_DATA_DIR": str(layout["data_dir"]),
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
        }
    )
    return env


def _run_tool(cmd: list[str], layout: dict[str, Path], runner) -> None:
    result = runner(
        cmd,
        cwd=str(layout["control"]),
        env=_tool_env(layout),
        check=False,
    )
    code = getattr(result, "returncode", 1)
    if code != 0:
        raise Qwen4SetupError(f"转换失败（退出码 {code}）：{Path(cmd[1]).name}")


def write_qwen4_profile(layout: dict[str, Path], *, vram_reserve_mib: int = 1536) -> None:
    layout["profile_json"].parent.mkdir(parents=True, exist_ok=True)
    config = {
        "exe": str(layout["engine_exe"]),
        "args": [
            "--pack",
            str(layout["pack"]),
            "--native",
            str(layout["trunk"]),
            "--native-dense-gguf",
            str(layout["trunk"]),
            "--ple-gguf",
            str(layout["shard2"]),
            "--expert-profile",
            str(layout["expert_profile"]),
            "--expert-cache",
            "auto",
            "--ple-io",
            "mmap",
            "--gpu",
            "0",
            "--kv",
            "int8",
            "--max-context",
            "32768",
            "--kv-grow",
            "--vram-reserve-mib",
            str(int(vram_reserve_mib)),
            "--prefill",
            "auto",
            "--spec",
            "2",
        ],
        "cwd": str(layout["work"]),
        "tokenizer": str(layout["tokenizer"]),
        "model_name": QWEN4_MODEL_ID,
        "arch": "qwen4exp_q4_lite",
        "log": str(layout["engine_log"]),
        "lib_dirs": [str(layout["engine"])],
        "port": QWEN4_PORT,
        "host": QWEN4_HOST,
        "drafting": "off",
        "effort": "off",
        "thinking": "off",
    }
    tmp = layout["profile_json"].with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(config, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
    )
    tmp.replace(layout["profile_json"])


def _write_json_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    tmp.replace(path)


def _scheme_matches_qwen(item: dict) -> bool:
    scheme_id = str(item.get("id") or "")
    if scheme_id in (QWEN4_SCHEME_ID, "qwen4-local-test"):
        return True
    api_base = str(item.get("api_base") or "").rstrip("/")
    model = str(item.get("model") or "").strip()
    return api_base == QWEN4_API_BASE.rstrip("/") and model == QWEN4_MODEL_ID


def _qwen_scheme_dict(name: str | None = None) -> dict:
    return {
        "id": QWEN4_SCHEME_ID,
        "name": name or QWEN4_SCHEME_NAME,
        "type": "openai",
        "api_base": QWEN4_API_BASE,
        "model": QWEN4_MODEL_ID,
        "proxy": "",
        "temperature": 0.3,
        "context_turns": 3,
        "thinking_style": "off",
        "streaming": True,
        "json_response": False,
        "no_system_role": False,
        "timeout_seconds": 30,
    }


def _strata_config(layout: dict[str, Path]) -> dict:
    return {
        "enabled": True,
        "install_dir": str(layout["root"]),
        "python": str(layout["python"]),
        "script": str(layout["script"]),
        "profile": str(layout["profile_json"]),
        "cwd": str(layout["control"]),
        "host": QWEN4_HOST,
        "port": QWEN4_PORT,
        "startup_timeout_seconds": 240,
        "log_path": str(layout["runtime_log"]),
        "env": {
            "APPDATA": str(layout["appdata"]),
            "LOCALAPPDATA": str(layout["localappdata"]),
            "STRATA_DATA_DIR": str(layout["data_dir"]),
        },
    }


def configure_qwen4(
    base_dir: Path | str,
    install_dir: Path | str,
    *,
    activate: bool = True,
) -> dict:
    """写入 config.json 的 strata 段，并新增/激活千问翻译方案。"""
    base = Path(base_dir)
    layout = qwen4_layout(install_dir)
    for key in ("appdata", "localappdata", "data_dir", "work"):
        layout[key].mkdir(parents=True, exist_ok=True)

    config_path = base / "config.json"
    if not config_path.exists() and (base / "config.example.json").is_file():
        shutil.copyfile(base / "config.example.json", config_path)
    if config_path.is_file():
        try:
            data = json.loads(config_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise Qwen4SetupError(f"读取 config.json 失败：{exc}") from exc
        if not isinstance(data, dict):
            raise Qwen4SetupError("config.json 顶层必须是对象")
    else:
        data = {}
    data["strata"] = _strata_config(layout)
    _write_json_atomic(config_path, data)

    try:
        store = load_scheme_store(base) or ensure_scheme_store(base)
        schemes = [dict(item) for item in store["schemes"]]
        removed_ids: list[str] = []
        kept: list[dict] = []
        existing: dict | None = None
        for item in schemes:
            if _scheme_matches_qwen(item) and str(item.get("id")) != QWEN4_SCHEME_ID:
                removed_ids.append(str(item.get("id")))
                continue
            if str(item.get("id")) == QWEN4_SCHEME_ID:
                existing = item
            kept.append(item)
        used_names = {
            str(item.get("name") or "")
            for item in kept
            if item is not existing
        }
        name = QWEN4_SCHEME_NAME
        if name in used_names:
            suffix = 2
            while f"{QWEN4_SCHEME_NAME} ({suffix})" in used_names:
                suffix += 1
            name = f"{QWEN4_SCHEME_NAME} ({suffix})"
        fresh = normalize_scheme(_qwen_scheme_dict(name))
        if existing is None:
            kept.append(fresh)
        else:
            existing.clear()
            existing.update(fresh)
        active = QWEN4_SCHEME_ID if activate else (store.get("active") or QWEN4_SCHEME_ID)
        if active not in {str(item.get("id")) for item in kept}:
            active = QWEN4_SCHEME_ID
        save_scheme_store(
            base,
            {"version": 2, "active": active, "schemes": kept},
        )
        for old_id in removed_ids:
            if old_id:
                try:
                    write_scheme_key(base, old_id, "")
                except ValueError:
                    pass
        write_scheme_key(base, QWEN4_SCHEME_ID, "local")
        if activate:
            ini_path = base / "用户设置.ini"
            if not ini_path.exists() and (base / "用户设置.example.ini").is_file():
                shutil.copyfile(base / "用户设置.example.ini", ini_path)
            update_ini(ini_path, {("翻译", "翻译方案"): name})
        loaded = load_scheme_store(base)
        for item in loaded["schemes"]:
            if str(item.get("id")) == QWEN4_SCHEME_ID:
                return item
        return fresh
    except (SchemeError, SettingsError, OSError) as exc:
        raise Qwen4SetupError(f"写入翻译方案失败：{exc}") from exc


def install_qwen4(
    base_dir: Path | str,
    install_dir: Path | str | None = None,
    *,
    log=print,
    on_stats=None,
    runner=subprocess.run,
    downloader=download_resumable,
    check_hardware: bool = True,
) -> dict:
    base = Path(base_dir)
    if install_dir is None:
        choice = choose_qwen4_install_dir(base)
        if not choice["ok"]:
            raise Qwen4SetupError(
                "磁盘空间不足：所有磁盘剩余空间都不够约 52GB"
                "（至少需要约 56GB 可用空间）。"
            )
        install_dir = choice["path"]
    layout = qwen4_layout(install_dir)

    if check_hardware:
        result = check_qwen4_hardware(base)
        if not result["ok"]:
            raise Qwen4SetupError(
                "本机配置不符合要求：\n" + "\n".join(result["problems"])
            )

    already = qwen4_installed(layout["root"])
    if not already:
        need = estimated_missing_bytes(layout["root"])
        free = _free_bytes(layout["root"])
        if free < need:
            raise Qwen4SetupError(
                f"安装目录所在磁盘空间不足：需要约 "
                f"{need / (1024 ** 3):.1f}GB，当前可用 "
                f"{free / (1024 ** 3):.1f}GB。请清理磁盘或选择其他目录。"
            )

    for key in (
        "root",
        "strata",
        "control",
        "engine",
        "model",
        "work",
        "downloads",
        "appdata",
        "localappdata",
        "data_dir",
    ):
        layout[key].mkdir(parents=True, exist_ok=True)

    if not (layout["script"].is_file() and layout["python"].is_file()):
        log("[1/7] 下载 Strata 控制端（约 60MB）……")
        downloader(
            STRATA_CONTROL_URL,
            layout["control_zip"],
            expected_size=CONTROL_ZIP_SIZE,
            mirrors=_mirror_urls(STRATA_CONTROL_URL),
            on_stats=on_stats,
            log=log,
        )
        log("解压 Strata 控制端……")
        _extract_zip(layout["control_zip"], layout["control"])
        layout["control_zip"].unlink(missing_ok=True)
        if not (layout["script"].is_file() and layout["python"].is_file()):
            raise Qwen4SetupError("Strata 控制端解压后缺少 python.exe 或 strata.py")
    else:
        log("[1/7] Strata 控制端已存在，跳过")

    if not layout["engine_exe"].is_file():
        log("[2/7] 下载 Strata 引擎（CUDA12，约 922MB）……")
        downloader(
            STRATA_ENGINE_URL,
            layout["engine_tar"],
            expected_size=ENGINE_TAR_SIZE,
            mirrors=_mirror_urls(STRATA_ENGINE_URL),
            on_stats=on_stats,
            log=log,
        )
        log("解压 Strata 引擎……")
        _extract_tar(layout["engine_tar"], layout["engine"])
        layout["engine_tar"].unlink(missing_ok=True)
        if not layout["engine_exe"].is_file():
            raise Qwen4SetupError("Strata 引擎解压后缺少 strata.exe")
    else:
        log("[2/7] Strata 引擎已存在，跳过")

    log("[3/7] 下载千问模型分片（约 32GB，支持断点续传）……")
    for key, (filename, expected) in zip(("shard1", "shard2"), MODEL_SHARDS):
        log(f"  下载 {filename}（约 {expected / (1024 ** 3):.1f}GB）……")
        downloader(
            _modelscope_url(filename),
            layout[key],
            expected_size=expected,
            on_stats=on_stats,
            log=log,
        )

    if _file_size(layout["trunk"]) != TRUNK_SIZE:
        log("[4/7] 拆分模型 trunk（约 20~30 秒）……")
        _run_tool(
            [
                str(layout["python"]),
                str(layout["control"] / "tools" / "qwen4_split_gguf.py"),
                "--gguf",
                str(layout["shard1"]),
                "--out",
                str(layout["trunk"]),
            ],
            layout,
            runner,
        )
        if _file_size(layout["trunk"]) != TRUNK_SIZE:
            raise Qwen4SetupError("模型 trunk 转换结果大小不符")
    else:
        log("[4/7] 模型 trunk 已存在，跳过")

    if not layout["pack_dense"].is_file() or not (
        layout["tokenizer"] / "tokenizer.json"
    ).is_file():
        log("[5/7] 生成 Strata 模型包（约 15~30 秒）……")
        _run_tool(
            [
                str(layout["python"]),
                str(layout["control"] / "tools" / "iq_pack.py"),
                "--gguf",
                str(layout["trunk"]),
                "--out",
                str(layout["pack"]),
                "--compat-bf16",
            ],
            layout,
            runner,
        )
        if not layout["pack_dense"].is_file():
            raise Qwen4SetupError("模型包生成失败：缺少 dense.bin")
    else:
        log("[5/7] Strata 模型包已存在，跳过")

    if not layout["expert_profile"].is_file():
        code = (
            f"import sys; sys.path.insert(0, {str(layout['control'])!r}); "
            "from strata_control import qwen4_family; "
            f"qwen4_family.write_uniform_profile({str(layout['expert_profile'])!r})"
        )
        _run_tool([str(layout["python"]), "-c", code], layout, runner)
        if not layout["expert_profile"].is_file():
            raise Qwen4SetupError("生成专家缓存配置失败")

    log("[6/7] 写入模型运行配置……")
    write_qwen4_profile(layout)
    _write_json_atomic(
        layout["marker"],
        {
            "model": QWEN4_MODEL_ID,
            "name": QWEN4_NAME,
            "version": STRATA_RELEASE,
            "install_dir": str(layout["root"]),
            "installed_at": datetime.now().isoformat(timespec="seconds"),
            "download_bytes": sum(size for _, size in MODEL_SHARDS),
        },
    )

    missing = missing_qwen4_files(layout["root"])
    if missing:
        raise Qwen4SetupError(
            "安装完成后校验失败，缺少文件：\n" + "\n".join(missing[:5])
        )

    log("[7/7] 写入机器人配置并激活翻译方案……")
    scheme = configure_qwen4(base, layout["root"], activate=True)
    log(f"完成：千问模型已安装到 {layout['root']}")
    log(f"已自动配置并切换到翻译方案：{scheme['name']}（可直接启动机器人）")
    return {
        "install_dir": str(layout["root"]),
        "scheme": scheme,
        "size_bytes": directory_size(layout["root"]),
    }


def qwen4_status(
    base_dir: Path | str, cfg: dict | None = None
) -> dict:
    base = Path(base_dir)
    data = _read_config(base) if cfg is None else cfg
    install_dir = qwen4_install_dir_from_cfg(data, base)
    exists = bool(install_dir and Path(install_dir).is_dir())
    installed = qwen4_installed(install_dir) if exists else False
    strata = (data or {}).get("strata")
    configured = bool(
        isinstance(strata, dict) and strata.get("enabled") and installed
    )

    scheme = None
    active = False
    try:
        store = load_scheme_store(base)
    except SchemeError:
        store = None
    if store:
        for item in store["schemes"]:
            if _scheme_matches_qwen(item):
                scheme = item
                active = str(store.get("active") or "") == str(item.get("id") or "")
                break
    return {
        "install_dir": str(install_dir) if install_dir else "",
        "exists": exists,
        "installed": installed,
        "configured": configured,
        "scheme": scheme,
        "scheme_active": active,
        "size_bytes": directory_size(install_dir) if exists and installed else 0,
    }


def _looks_like_qwen_install(path: Path | None) -> bool:
    if not path:
        return False
    folder = Path(path)
    if not folder.is_dir():
        return False
    if (folder / "qwen4-install.json").is_file():
        return True
    if (folder / "strata" / "control" / "strata.py").is_file() and (
        folder / "work" / "strata-qwen4.json"
    ).is_file():
        return True
    return False


def remove_qwen4(
    base_dir: Path | str,
    *,
    install_dir: Path | str | None = None,
    delete_files: bool = True,
) -> dict:
    """删除千问翻译方案、strata 配置和已下载的模型文件。"""
    base = Path(base_dir)
    config_path = base / "config.json"
    cfg: dict = {}
    if config_path.is_file():
        try:
            loaded = json.loads(config_path.read_text(encoding="utf-8-sig"))
            if isinstance(loaded, dict):
                cfg = loaded
        except (OSError, ValueError):
            cfg = {}
    target_dir = (
        Path(install_dir)
        if install_dir is not None
        else qwen4_install_dir_from_cfg(cfg, base)
    )
    if isinstance(cfg.get("strata"), dict):
        cfg.pop("strata", None)
        try:
            _write_json_atomic(config_path, cfg)
        except OSError as exc:
            raise Qwen4SetupError(f"清除 config.json 配置失败：{exc}") from exc

    removed_schemes: list[dict] = []
    remaining_schemes: list[dict] = []
    new_active = ""
    scheme_name_changed = False
    try:
        store = load_scheme_store(base)
        if store is not None:
            for item in store["schemes"]:
                if _scheme_matches_qwen(item):
                    removed_schemes.append(dict(item))
                else:
                    remaining_schemes.append(dict(item))
            if removed_schemes:
                old_active = str(store.get("active") or "")
                if not remaining_schemes:
                    fallback = normalize_scheme(
                        {
                            "id": "deepseek",
                            "name": "DeepSeek",
                            "type": "openai",
                            "api_base": "https://api.deepseek.com",
                            "model": "deepseek-flash",
                            "thinking_style": "deepseek",
                        }
                    )
                    remaining_schemes.append(fallback)
                remaining_ids = {
                    str(item.get("id")) for item in remaining_schemes
                }
                new_active = old_active if old_active in remaining_ids else str(
                    remaining_schemes[0]["id"]
                )
                active_changed = old_active != new_active
                save_scheme_store(
                    base,
                    {
                        "version": 2,
                        "active": new_active,
                        "schemes": remaining_schemes,
                    },
                )
                for item in removed_schemes:
                    scheme_id = str(item.get("id") or "")
                    if scheme_id:
                        try:
                            write_scheme_key(base, scheme_id, "")
                        except ValueError:
                            pass
                active_scheme = next(
                    item
                    for item in remaining_schemes
                    if str(item.get("id")) == new_active
                )
                ini_path = base / "用户设置.ini"
                current_ini_scheme = ""
                if ini_path.is_file():
                    try:
                        current_ini_scheme = str(
                            read_ini(ini_path)
                            .get("翻译", {})
                            .get("翻译方案", "")
                        )
                    except SettingsError:
                        current_ini_scheme = ""
                removed_refs = {
                    str(item.get("id") or "")
                    for item in removed_schemes
                } | {
                    str(item.get("name") or "")
                    for item in removed_schemes
                }
                scheme_name_changed = bool(
                    active_changed or current_ini_scheme in removed_refs
                )
                if scheme_name_changed and ini_path.is_file():
                    update_ini(
                        ini_path,
                        {("翻译", "翻译方案"): str(active_scheme["name"])},
                    )
    except (SchemeError, SettingsError, OSError) as exc:
        raise Qwen4SetupError(f"删除翻译方案失败：{exc}") from exc

    deleted = False
    bytes_freed = 0
    delete_error = ""
    if (
        delete_files
        and target_dir is not None
        and _looks_like_qwen_install(target_dir)
    ):
        bytes_freed = directory_size(target_dir)
        try:
            terminate_processes_under(target_dir)
            for attempt in range(6):
                try:
                    shutil.rmtree(target_dir)
                    deleted = True
                    break
                except OSError as exc:
                    delete_error = str(exc)
                    if attempt < 5:
                        time.sleep(0.5)
            if not deleted and not delete_error:
                delete_error = "模型目录仍在被占用"
        except OSError as exc:
            delete_error = str(exc)
    return {
        "install_dir": str(target_dir) if target_dir else "",
        "removed_schemes": [str(item.get("id")) for item in removed_schemes],
        "active_changed": scheme_name_changed,
        "active": new_active,
        "deleted": deleted,
        "bytes_freed": bytes_freed,
        "delete_error": delete_error,
    }
