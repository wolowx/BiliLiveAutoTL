# -*- coding: utf-8 -*-
"""Ollama 与本地翻译模型：检测、显存/内存匹配、ollama pull。"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import zipfile
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

from src.asr_setup import detect_nvidia_gpus
from src.win_process import terminate_processes_under

log = logging.getLogger("autotl.ollama_setup")

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODELS_DIR = ROOT / "data" / "ollama" / "models"
DEFAULT_RUNTIME_DIR = ROOT / "data" / "runtime" / "ollama"

_VRAM_RE = re.compile(r"(\d+)\s*MiB", re.IGNORECASE)
_VERSION_RE = re.compile(r"(\d+(?:\.\d+)+)")


class OllamaSetupError(Exception):
    pass


def parse_vram_gb(text: str) -> float:
    values = [int(value) for value in _VRAM_RE.findall(str(text or ""))]
    if not values:
        return 0.0
    return round(max(values) / 1024.0, 1)


def runtime_dir(root: Path | None = None) -> Path:
    return Path(root or ROOT) / "data" / "runtime" / "ollama"


def managed_ollama(root: Path | None = None) -> str | None:
    """返回项目托管的绿色版 ollama.exe；没有或失效返回 None。"""
    base = runtime_dir(root)
    try:
        data = json.loads((base / "current.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    value = data.get("path")
    if not isinstance(value, str) or not value:
        return None
    path = Path(value)
    if not path.is_absolute():
        path = base / path
    if path.is_file():
        return str(path.resolve())
    return None


def find_ollama(cfg: dict | None = None, root: Path | None = None) -> str | None:
    configured = str(
        ((cfg or {}).get("translation") or {}).get("ollama_exe") or ""
    ).strip()
    if configured and Path(configured).is_file():
        return configured

    candidates = []
    which = shutil.which("ollama")
    if which:
        candidates.append(which)
    managed = managed_ollama(root)
    if managed:
        candidates.append(managed)
    candidates.append(r"E:\Ollama\ollama.exe")
    local_appdata = os.environ.get("LOCALAPPDATA")
    if local_appdata:
        candidates.append(
            str(Path(local_appdata) / "Programs" / "Ollama" / "ollama.exe")
        )
    base = Path(root or ROOT)
    candidates.append(str(base / "data" / "ollama" / "ollama.exe"))
    for item in candidates:
        if Path(item).is_file():
            return item
    return None


def ollama_version(exe: str, runner=subprocess.run) -> str:
    kwargs = {}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = runner(
            [str(exe), "--version"],
            capture_output=True,
            text=True,
            timeout=20,
            **kwargs,
        )
    except Exception as exc:
        raise OllamaSetupError(f"无法运行 Ollama: {exc}") from exc
    text = f"{getattr(proc, 'stdout', '') or ''}\n{getattr(proc, 'stderr', '') or ''}"
    match = _VERSION_RE.search(text)
    return match.group(1) if match else ""


def _safe_extract(archive: Path, dest: Path) -> None:
    with zipfile.ZipFile(archive) as bundle:
        for member in bundle.infolist():
            name = member.filename.replace("\\", "/")
            parts = Path(name).parts
            if name.startswith("/") or ".." in parts:
                raise OllamaSetupError(f"压缩包里有不安全路径: {member.filename}")
        bundle.extractall(dest)


def install_ollama(
    archive: Path,
    version: str,
    runtime_root: Path | None = None,
    *,
    verify=None,
) -> Path:
    """解压官方绿色版 zip，安装到 data/runtime/ollama/<version>/。"""
    archive = Path(archive)
    if not archive.is_file():
        raise OllamaSetupError(f"找不到 Ollama 压缩包: {archive}")
    if archive.suffix.lower() != ".zip":
        raise OllamaSetupError("只支持官方绿色版 zip，不支持安装程序 exe")

    match = _VERSION_RE.search(str(version))
    if match is None:
        raise OllamaSetupError(f"无法识别 Ollama 版本: {version!r}")
    canonical = match.group(1)
    base = Path(runtime_root or runtime_dir())
    base.mkdir(parents=True, exist_ok=True)

    extract_dir = base / f".extract-{os.getpid()}"
    staging = base / f"{canonical}.part"
    try:
        if extract_dir.exists():
            shutil.rmtree(extract_dir)
        extract_dir.mkdir(parents=True)
        try:
            _safe_extract(archive, extract_dir)
        except zipfile.BadZipFile as exc:
            raise OllamaSetupError(f"Ollama 压缩包损坏: {exc}") from exc

        candidates = sorted(
            extract_dir.rglob("ollama.exe"), key=lambda path: len(path.parts)
        )
        if not candidates:
            raise OllamaSetupError("压缩包里没有 ollama.exe")
        source_root = candidates[0].parent

        if staging.exists():
            shutil.rmtree(staging)
        shutil.copytree(source_root, staging)
        staged_exe = staging / candidates[0].name

        checker = verify or ollama_version
        try:
            reported = checker(str(staged_exe))
        except Exception as exc:
            raise OllamaSetupError(f"Ollama 校验失败: {exc}") from exc
        if not reported:
            raise OllamaSetupError("Ollama 校验失败：无法读取版本号")
        reported_match = _VERSION_RE.search(str(reported))
        if reported_match is None:
            raise OllamaSetupError(f"Ollama 版本号无法识别: {reported}")
        if reported_match.group(1) != canonical:
            raise OllamaSetupError(
                f"Ollama 版本不符：期望 {canonical}，实际 {reported}"
            )

        target_dir = base / canonical
        if target_dir.exists():
            shutil.rmtree(target_dir)
        staging.replace(target_dir)
        target = target_dir / staged_exe.name

        current = {
            "version": canonical,
            "path": f"{canonical}/{target.name}",
            "installed_at": datetime.now().isoformat(timespec="seconds"),
        }
        temp = base / "current.json.part"
        temp.write_text(
            json.dumps(current, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temp.replace(base / "current.json")
        log.info("Ollama 已安装：%s", target)
        return target
    finally:
        if extract_dir.exists():
            shutil.rmtree(extract_dir, ignore_errors=True)
        if staging.exists() and not (base / canonical).exists():
            shutil.rmtree(staging, ignore_errors=True)


def load_model_catalog(path: Path) -> list[dict]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise OllamaSetupError(f"读取模型清单失败: {exc}") from exc
    models = data.get("models") if isinstance(data, dict) else None
    if not isinstance(models, list) or not models:
        raise OllamaSetupError("模型清单为空")
    for model in models:
        if not isinstance(model, dict) or not model.get("id"):
            raise OllamaSetupError("模型清单里有缺少 id 的条目")
        for key in ("size_gb", "min_vram_gb", "min_ram_gb"):
            value = model.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise OllamaSetupError(f"{model['id']} 的 {key} 必须是数字")
    return models


def recommend_models(models: list[dict], hardware: dict) -> list[dict]:
    vram = float(hardware.get("vram_gb") or 0)
    ram = float(hardware.get("ram_gb") or 0)
    disk = float(hardware.get("disk_free_gb") or 0)
    result = []
    for model in models:
        item = dict(model)
        size = float(model.get("size_gb") or 0)
        need_vram = float(model.get("min_vram_gb") or 0)
        need_ram = float(model.get("min_ram_gb") or 0)
        if disk < size + 2:
            item["level"] = "不适合"
            item["reason"] = f"磁盘空间不足（需要约 {size + 2:.0f}GB）"
        elif ram < need_ram:
            item["level"] = "不适合"
            item["reason"] = f"内存不足（需要约 {need_ram:.0f}GB）"
        elif vram < need_vram + 1:
            item["level"] = "可尝试（显存不足会变慢）"
            item["reason"] = (
                f"需要约 {need_vram:.0f}GB 显存（建议再留 1GB 余量），"
                f"当前 {vram:.0f}GB"
            )
        else:
            item["level"] = "推荐"
            item["reason"] = f"适合当前 {vram:.0f}GB 显存"
        result.append(item)
    return result


def ollama_running(client=None) -> bool:
    import httpx

    own = client is None
    if own:
        client = httpx.Client(timeout=1.0, trust_env=False)
    try:
        response = client.get("http://127.0.0.1:11434/api/version")
        return 200 <= int(response.status_code) < 300
    except Exception:
        return False
    finally:
        if own:
            client.close()


def installed_models(exe: str | None = None, client=None) -> list[str]:
    """通过 Ollama 本地 HTTP API 读取已安装模型，避免 `ollama list` 拉起服务卡住。"""
    import httpx

    own = client is None
    if own:
        client = httpx.Client(timeout=2.0, trust_env=False)
    try:
        response = client.get("http://127.0.0.1:11434/api/tags")
        response.raise_for_status()
        data = response.json()
        models = data.get("models") if isinstance(data, dict) else None
        if not isinstance(models, list):
            return []
        return [
            str(item["name"])
            for item in models
            if isinstance(item, dict) and item.get("name")
        ]
    except Exception:
        return []
    finally:
        if own:
            client.close()


def pull_model(
    exe: str,
    model_id: str,
    models_dir: Path,
    runner=subprocess.run,
) -> None:
    models_dir = Path(models_dir)
    models_dir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["OLLAMA_MODELS"] = str(models_dir)
    proc = runner(
        [exe, "pull", model_id],
        env=env,
        check=False,
    )
    if getattr(proc, "returncode", 1) != 0:
        raise OllamaSetupError(f"ollama pull 失败: {model_id}")


def model_download_url(entry: dict) -> str:
    """ModelScope 文件直链；没有 download 配置时返回空字符串。"""
    source = (entry or {}).get("download") or {}
    if source.get("kind") != "modelscope":
        return ""
    repo = str(source.get("repo") or "").strip()
    file = str(source.get("file") or "").strip()
    revision = str(source.get("revision") or "master").strip()
    if not repo or not file:
        return ""
    return (
        "https://modelscope.cn/api/v1/models/"
        f"{repo}/repo?Revision={quote(revision, safe='')}"
        f"&FilePath={quote(file, safe='/')}"
    )


def _safe_model_name(model_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(model_id))


def ensure_model(
    model_id: str,
    *,
    ollama_exe: str,
    models_dir: Path,
    catalog: list[dict] | None = None,
    runner=subprocess.run,
    downloader=None,
    progress=None,
    on_stats=None,
) -> str:
    """有 ModelScope GGUF 配置时下载并 ollama create，否则回退 ollama pull。"""
    models_dir = Path(models_dir)
    models_dir.mkdir(parents=True, exist_ok=True)
    entries = {
        str(item.get("id")): item for item in (catalog or []) if item.get("id")
    }
    entry = entries.get(model_id)
    url = model_download_url(entry or {})
    if not url:
        pull_model(ollama_exe, model_id, models_dir, runner)
        return model_id

    source = entry["download"]
    filename = Path(str(source.get("file") or "")).name
    gguf = models_dir / "gguf" / filename
    if downloader is None:
        from src.components import download_to_file

        downloader = download_to_file
    downloader(
        url,
        gguf,
        connections=4,
        resume=True,
        progress=progress,
        on_stats=on_stats,
    )

    modelfile = models_dir / "modelfiles" / (
        _safe_model_name(model_id) + ".Modelfile"
    )
    modelfile.parent.mkdir(parents=True, exist_ok=True)
    modelfile.write_text(
        f'FROM "{gguf.as_posix()}"\n', encoding="utf-8"
    )

    env = os.environ.copy()
    env["OLLAMA_MODELS"] = str(models_dir)
    proc = runner(
        [ollama_exe, "create", model_id, "-f", str(modelfile)],
        env=env,
        check=False,
    )
    if getattr(proc, "returncode", 1) != 0:
        raise OllamaSetupError(f"ollama create 失败: {model_id}")
    return model_id


def _total_ram_gb() -> float:
    if os.name != "nt":
        try:
            return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / (
                1024**3
            )
        except (ValueError, OSError, AttributeError):
            return 0.0

    import ctypes

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    status = MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(status)
    try:
        ok = ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    except Exception:
        return 0.0
    if not ok:
        return 0.0
    return round(status.ullTotalPhys / (1024**3), 1)


def update_config_ollama(
    config_path: Path,
    *,
    exe: Path | None = None,
    models_dir: Path | None = None,
) -> None:
    path = Path(config_path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise OllamaSetupError(f"读取配置失败: {exc}") from exc
    if not isinstance(data, dict):
        raise OllamaSetupError("配置格式错误")
    translation = data.get("translation")
    if not isinstance(translation, dict):
        translation = {}
        data["translation"] = translation
    if exe is not None:
        translation["ollama_exe"] = str(exe)
    if models_dir is not None:
        translation["ollama_models_dir"] = str(models_dir)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def hardware_info(root: Path | None = None, runner=subprocess.run) -> dict:
    gpus = detect_nvidia_gpus(runner)
    vram = max((parse_vram_gb(item) for item in gpus), default=0.0)
    try:
        free = shutil.disk_usage(root or ROOT).free / (1024**3)
    except OSError:
        free = 0.0
    return {
        "gpus": gpus,
        "vram_gb": vram,
        "ram_gb": _total_ram_gb(),
        "disk_free_gb": round(free, 1),
    }

def _directory_size(path: Path) -> int:
    total = 0
    target = Path(path)
    if target.is_file():
        try:
            return target.stat().st_size
        except OSError:
            return 0
    if not target.exists():
        return 0
    for item in target.rglob("*"):
        try:
            if item.is_file():
                total += item.stat().st_size
        except OSError:
            continue
    return total


def ollama_models_dirs(
    root: Path | None = None, cfg: dict | None = None
) -> list[Path]:
    """返回本程序管理的 Ollama 模型目录（存在或配置过的）。"""
    base = Path(root or ROOT)
    candidates: list[Path] = []
    configured = str(
        ((cfg or {}).get("translation") or {}).get("ollama_models_dir") or ""
    ).strip()
    if configured:
        candidates.append(Path(configured))
    candidates.append(base / "data" / "ollama" / "models")
    result: list[Path] = []
    seen: set[str] = set()
    for item in candidates:
        key = str(item.resolve()) if item.exists() else str(item)
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def _safe_managed_dir(path: Path, base: Path) -> bool:
    try:
        resolved = Path(path).resolve()
        base_resolved = base.resolve()
    except OSError:
        return False
    if resolved == base_resolved:
        return False
    if len(resolved.parts) <= 2:
        return False
    return True


def remove_managed_ollama(
    root: Path | None = None, config_path: Path | None = None
) -> dict:
    """删除项目托管的 Ollama 绿色版及其下载包，清掉指向它的配置。"""
    base = Path(root or ROOT)
    runtime = runtime_dir(base)
    bytes_freed = _directory_size(runtime)
    removed_paths: list[str] = []
    if runtime.exists() and _safe_managed_dir(runtime, base):
        terminate_processes_under(runtime)
        shutil.rmtree(runtime)
        removed_paths.append(str(runtime))
    downloads = base / "data" / "runtime" / "downloads"
    if downloads.is_dir():
        for archive in downloads.glob("ollama-*"):
            try:
                if archive.is_file():
                    bytes_freed += archive.stat().st_size
                    archive.unlink()
                    removed_paths.append(str(archive))
            except OSError:
                continue
    cfg_path = Path(config_path) if config_path else base / "config.json"
    cleared = False
    if removed_paths and cfg_path.is_file():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            translation = data.get("translation")
            exe = (
                str((translation or {}).get("ollama_exe") or "").strip()
                if isinstance(translation, dict)
                else ""
            )
            if exe:
                try:
                    inside = Path(exe).resolve().is_relative_to(
                        runtime.resolve()
                    )
                except (OSError, ValueError):
                    inside = False
                if inside:
                    translation["ollama_exe"] = ""
                    tmp = cfg_path.with_suffix(cfg_path.suffix + ".tmp")
                    tmp.write_text(
                        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8",
                    )
                    tmp.replace(cfg_path)
                    cleared = True
        except (OSError, ValueError):
            pass
    return {
        "removed": bool(removed_paths),
        "paths": removed_paths,
        "bytes_freed": bytes_freed,
        "config_cleared": cleared,
    }


def remove_ollama_models(
    root: Path | None = None, cfg: dict | None = None
) -> dict:
    """删除下载到本程序的 Ollama 模型文件。"""
    base = Path(root or ROOT)
    removed: list[str] = []
    bytes_freed = 0
    for directory in ollama_models_dirs(base, cfg):
        if not directory.exists():
            continue
        if not _safe_managed_dir(directory, base):
            continue
        size = _directory_size(directory)
        shutil.rmtree(directory)
        bytes_freed += size
        removed.append(str(directory))
    return {
        "removed": bool(removed),
        "paths": removed,
        "bytes_freed": bytes_freed,
    }
