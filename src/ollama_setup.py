# -*- coding: utf-8 -*-
"""Ollama 与本地翻译模型：检测、显存/内存匹配、ollama pull。"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
from pathlib import Path

from src.asr_setup import detect_nvidia_gpus

log = logging.getLogger("autotl.ollama_setup")

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODELS_DIR = ROOT / "data" / "ollama" / "models"

_VRAM_RE = re.compile(r"(\d+)\s*MiB", re.IGNORECASE)


class OllamaSetupError(Exception):
    pass


def parse_vram_gb(text: str) -> float:
    values = [int(value) for value in _VRAM_RE.findall(str(text or ""))]
    if not values:
        return 0.0
    return round(max(values) / 1024.0, 1)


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
