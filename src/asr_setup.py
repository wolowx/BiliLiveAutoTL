# -*- coding: utf-8 -*-
"""ASR 运行时与模型安装：创建独立 venv、安装 FunASR/PyTorch、下载 SenseVoice。"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

log = logging.getLogger("autotl.asr_setup")

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL_ID = "iic/SenseVoiceSmall"
FLAVORS = ("cuda", "cpu")
PIP_INDEX = "https://pypi.tuna.tsinghua.edu.cn/simple"


class AsrSetupError(Exception):
    pass


def detect_nvidia_gpus(runner=subprocess.run) -> list[str]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    try:
        proc = runner(
            [
                exe,
                "--query-gpu=name,memory.total",
                "--format=csv,noheader",
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except Exception:
        return []
    if getattr(proc, "returncode", 1) != 0:
        return []
    return [
        line.strip()
        for line in str(getattr(proc, "stdout", "") or "").splitlines()
        if line.strip()
    ]


def venv_python(venv_dir: Path) -> Path:
    venv_dir = Path(venv_dir)
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def managed_python(root: Path | None = None) -> Path:
    base = Path(root or ROOT)
    if os.name == "nt":
        return base / "data" / "runtime" / "python312" / "python.exe"
    return base / "data" / "runtime" / "python312" / "bin" / "python3"


def python_candidates(root: Path | None = None) -> list[list[str]]:
    base = Path(root or ROOT)
    candidates: list[list[str]] = []
    managed = managed_python(base)
    if managed.is_file():
        candidates.append([str(managed)])
    if shutil.which("py"):
        candidates.append(["py", "-3.12"])
    if sys.executable:
        candidates.append([sys.executable])
    if shutil.which("python"):
        candidates.append(["python"])
    seen = set()
    unique = []
    for item in candidates:
        key = tuple(item)
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique


def _run_checked(
    runner, cmd, *, capture: bool = True, cwd: Path | None = None
) -> None:
    kwargs = {"capture_output": True, "text": True} if capture else {}
    if cwd is not None:
        kwargs["cwd"] = str(cwd)
    proc = runner(cmd, **kwargs)
    if getattr(proc, "returncode", 1) != 0:
        stderr = getattr(proc, "stderr", "") or ""
        raise AsrSetupError(
            f"命令失败（{getattr(proc, 'returncode', '?')}）：{' '.join(cmd)}\n{stderr}"
        )


def ensure_asr_runtime(
    root: Path | None = None,
    flavor: str = "cuda",
    *,
    python_cmd: list[str] | None = None,
    runner=subprocess.run,
    verify=None,
    capture: bool = True,
) -> Path:
    """创建 data/asr-venv 并安装 FunASR 运行时；返回 venv python。"""
    if flavor not in FLAVORS:
        raise AsrSetupError(f"不支持的运行时类型: {flavor}")

    base = Path(root or ROOT)
    candidates = python_candidates(base)
    python_cmd = python_cmd or (candidates[0] if candidates else None)
    if not python_cmd:
        raise AsrSetupError("找不到 Python 3.12，请先安装 Python 3.12")

    venv_dir = base / "data" / "asr-venv"
    python = venv_python(venv_dir)
    if not python.is_file():
        _run_checked(
            runner,
            [*python_cmd, "-m", "venv", str(venv_dir)],
            capture=capture,
            cwd=base,
        )

    requirements = base / f"requirements-asr-{flavor}.txt"
    if not requirements.is_file():
        requirements = ROOT / f"requirements-asr-{flavor}.txt"
    if not requirements.is_file():
        raise AsrSetupError(f"找不到依赖文件: {requirements}")

    _run_checked(
        runner,
        [
            str(python),
            "-m",
            "pip",
            "install",
            "--upgrade",
            "pip",
            "-i",
            PIP_INDEX,
        ],
        capture=capture,
        cwd=base,
    )
    _run_checked(
        runner,
        [
            str(python),
            "-m",
            "pip",
            "install",
            "-r",
            str(requirements),
            "-i",
            PIP_INDEX,
        ],
        capture=capture,
        cwd=base,
    )

    if verify is None:
        def verify(_python) -> bool:
            proc = runner(
                [str(python), "-c", "import torch, funasr; print('ok')"],
                capture_output=True,
                text=True,
            )
            return getattr(proc, "returncode", 1) == 0

    if not verify(python):
        raise AsrSetupError("ASR 运行时自检失败（无法 import torch/funasr）")

    state_dir = base / "data" / "runtime"
    state_dir.mkdir(parents=True, exist_ok=True)
    state = {
        "flavor": flavor,
        "python": python.relative_to(base).as_posix(),
        "installed_at": datetime.now().isoformat(timespec="seconds"),
    }
    (state_dir / "asr.json").write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    log.info("ASR 运行时已安装：%s", python)
    return python


def asr_install_state(root: Path | None = None, cfg: dict | None = None) -> dict:
    runtime = asr_runtime_status(root)
    configured = str(
        ((cfg or {}).get("asr") or {}).get("python_path") or ""
    ).strip()
    external = bool(configured and Path(configured).is_file())
    return {
        "managed": runtime["installed"],
        "external": external,
        "needs_install": not runtime["installed"] and not external,
        "python": configured or runtime["python"],
        "flavor": runtime["flavor"],
    }


def asr_runtime_status(root: Path | None = None) -> dict:
    base = Path(root or ROOT)
    state_path = base / "data" / "runtime" / "asr.json"
    state = {}
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}

    python_value = state.get("python") if isinstance(state, dict) else ""
    if isinstance(python_value, str) and python_value:
        python = Path(python_value)
        if not python.is_absolute():
            python = base / python
    else:
        python = venv_python(base / "data" / "asr-venv")

    return {
        "installed": python.is_file(),
        "flavor": str(state.get("flavor") or ""),
        "python": str(python),
        "state_path": str(state_path),
    }


def _resolve_model_dir(model_path: Path) -> tuple[bool, Path | None]:
    path = Path(model_path)
    snapshots = path / "snapshots"
    if snapshots.is_dir():
        dirs = sorted(item for item in snapshots.iterdir() if item.is_dir())
        if dirs:
            return True, dirs[-1]
    if path.is_dir() and any(
        (path / name).is_file()
        for name in ("model.pt", "model.bin", "config.yaml")
    ):
        return True, path
    return False, None


def _dir_size(path: Path) -> int:
    total = 0
    try:
        for item in Path(path).rglob("*"):
            if item.is_file():
                total += item.stat().st_size
    except OSError:
        pass
    return total


def asr_model_status(model_path: Path) -> dict:
    installed, snapshot = _resolve_model_dir(Path(model_path))
    return {
        "installed": installed,
        "path": str(model_path),
        "snapshot": str(snapshot) if snapshot else "",
        "size_bytes": _dir_size(Path(model_path)),
    }


def _download_with_modelscope(
    model_id: str, cache_dir: Path, python: list[str]
) -> None:
    code = (
        "from modelscope import snapshot_download;"
        f"p = snapshot_download({model_id!r}, cache_dir={str(cache_dir)!r});"
        "print('DOWNLOADED', p)"
    )
    proc = subprocess.run(
        [*python, "-c", code],
        check=False,
    )
    if proc.returncode != 0:
        raise AsrSetupError("ModelScope 下载失败")


def download_asr_model(
    root: Path | None = None,
    *,
    python: list[str],
    model_id: str = DEFAULT_MODEL_ID,
    downloader=None,
) -> Path:
    base = Path(root or ROOT)
    cache_dir = base / "data" / "models"
    cache_dir.mkdir(parents=True, exist_ok=True)
    download = downloader or _download_with_modelscope
    download(model_id, cache_dir, python)

    model_path = cache_dir / model_id.replace("/", "--")
    status = asr_model_status(model_path)
    if not status["installed"]:
        raise AsrSetupError(f"模型下载后未找到有效文件: {model_path}")
    log.info("ASR 模型已下载：%s", model_path)
    return model_path


def update_config_asr_paths(
    config_path: Path,
    *,
    python_path: Path | None = None,
    model_path: Path | None = None,
) -> None:
    path = Path(config_path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise AsrSetupError(f"读取配置失败: {exc}") from exc
    if not isinstance(data, dict):
        raise AsrSetupError("配置格式错误")
    asr = data.get("asr")
    if not isinstance(asr, dict):
        asr = {}
        data["asr"] = asr
    if python_path is not None:
        asr["python_path"] = str(python_path)
    if model_path is not None:
        asr["model_path"] = str(model_path)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
