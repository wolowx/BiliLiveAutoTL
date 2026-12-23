# -*- coding: utf-8 -*-
"""ASR 运行时与模型安装：创建独立 venv、安装 FunASR/PyTorch、下载 SenseVoice。"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

log = logging.getLogger("autotl.asr_setup")

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL_ID = "iic/SenseVoiceSmall"
MODELSCOPE_REVISION = "master"
MODEL_REQUIRED_FILES = (
    "model.pt",
    "config.yaml",
    "tokens.json",
    "am.mvn",
    "chn_jpn_yue_eng_ko_spectok.bpe.model",
)
FLAVORS = ("cuda", "cpu")
PIP_INDEX = "https://pypi.tuna.tsinghua.edu.cn/simple"
VC_RUNTIME_DLLS = ("msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll")
_DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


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
    if os.name == "nt":
        bundled = base / "python" / "python.exe"
    else:
        bundled = base / "python" / "bin" / "python3"
    if bundled.is_file():
        candidates.append([str(bundled)])
    if sys.executable:
        exe = Path(sys.executable)
        if exe.name.lower() == "pythonw.exe":
            console = exe.with_name("python.exe")
            if console.is_file():
                exe = console
        candidates.append([str(exe)])
    if shutil.which("py"):
        candidates.append(["py", "-3.12"])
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


def install_vc_runtime(base: Path, venv_dir: Path) -> int:
    """把随包附带的 VC++ 运行库放到 torch/lib。

    Windows 上 PyTorch 的 c10.dll 依赖 msvcp140/vcruntime140；
    部分干净系统缺少或版本过旧，会报 WinError 1114/126。
    放在 torch/lib 可被 torch 的 DLL 加载目录优先找到。
    """
    if os.name != "nt":
        return 0
    src_dir = Path(base) / "assets" / "vc_runtime"
    if not src_dir.is_dir():
        src_dir = ROOT / "assets" / "vc_runtime"
    target = Path(venv_dir) / "Lib" / "site-packages" / "torch" / "lib"
    if not src_dir.is_dir() or not target.is_dir():
        return 0
    copied = 0
    for name in VC_RUNTIME_DLLS:
        src = src_dir / name
        if not src.is_file():
            continue
        dest = target / name
        try:
            data = src.read_bytes()
            if dest.is_file() and dest.read_bytes() == data:
                continue
            dest.write_bytes(data)
            copied += 1
        except OSError:
            continue
    return copied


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

    install_vc_runtime(base, venv_dir)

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
        "requirements_hash": hashlib.sha256(
            requirements.read_bytes()
        ).hexdigest(),
    }
    (state_dir / "asr.json").write_text(
        json.dumps(state, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    log.info("ASR 运行时已安装：%s", python)
    return python


def asr_install_state(root: Path | None = None, cfg: dict | None = None) -> dict:
    info = asr_runtime_info(root, cfg)
    return {
        "managed": info["managed"],
        "external": info["external"],
        "needs_install": not info["installed"],
        "python": info["python"],
        "flavor": info["flavor"],
    }


def _venv_site_packages(python: Path) -> Path | None:
    root = Path(python).parent.parent
    win_site = root / "Lib" / "site-packages"
    if win_site.is_dir():
        return win_site
    lib_dir = root / "lib"
    if lib_dir.is_dir():
        for candidate in sorted(lib_dir.glob("python*/site-packages")):
            if candidate.is_dir():
                return candidate
    return None


def _runtime_files_ready(python: Path) -> bool:
    site = _venv_site_packages(python)
    if site is None:
        return False
    return (
        (site / "torch" / "version.py").is_file()
        and (site / "funasr" / "__init__.py").is_file()
    )


def asr_runtime_status(root: Path | None = None) -> dict:
    base = Path(root or ROOT)
    state_path = base / "data" / "runtime" / "asr.json"
    state = {}
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    if not isinstance(state, dict):
        state = {}

    python_value = state.get("python")
    if isinstance(python_value, str) and python_value:
        python = Path(python_value)
        if not python.is_absolute():
            python = base / python
    else:
        python = venv_python(base / "data" / "asr-venv")

    # 安装中断时 data/asr-venv/Scripts/python.exe 可能已经存在，
    # 必须同时有完成标记（asr.json）以及 torch/funasr 包才算已安装。
    installed = (
        bool(state)
        and python.is_file()
        and _runtime_files_ready(python)
    )
    return {
        "installed": installed,
        "flavor": str(state.get("flavor") or ""),
        "python": str(python),
        "state_path": str(state_path),
    }


def asr_runtime_info(root: Path | None = None, cfg: dict | None = None) -> dict:
    """解析当前实际使用的 ASR Python；忽略不存在的外部旧路径。"""
    base = Path(root or ROOT)
    runtime = asr_runtime_status(base)
    configured = str(
        ((cfg or {}).get("asr") or {}).get("python_path") or ""
    ).strip()
    configured_path = Path(configured) if configured else None
    configured_ok = bool(configured_path and configured_path.is_file())
    same_managed = False
    if configured_ok:
        managed_path = Path(runtime["python"])
        try:
            same_managed = (
                configured_path.resolve() == managed_path.resolve()
            )
        except OSError:
            same_managed = str(configured_path) == str(managed_path)
    managed = bool(runtime["installed"])
    external = bool(configured_ok and not same_managed)
    if external:
        source = "external"
        python = configured
        flavor = ""
    elif managed:
        source = "managed"
        python = runtime["python"]
        flavor = runtime["flavor"]
    else:
        source = "none"
        python = runtime["python"]
        flavor = runtime["flavor"]
    return {
        "installed": source != "none",
        "managed": managed,
        "external": external,
        "source": source,
        "python": python,
        "configured": configured,
        "flavor": flavor,
        "state_path": runtime["state_path"],
    }


def default_model_path(
    root: Path | None = None, model_id: str = DEFAULT_MODEL_ID
) -> Path:
    base = Path(root or ROOT)
    return base / "data" / "models" / model_id.replace("/", "--")


def asr_model_path(
    root: Path | None = None, cfg: dict | None = None
) -> Path:
    """解析模型目录；配置路径失效时回退到项目 data/models 目录。"""
    base = Path(root or ROOT)
    local = default_model_path(base)
    configured = str(
        ((cfg or {}).get("asr") or {}).get("model_path") or ""
    ).strip()
    if configured:
        configured_path = Path(configured)
        if asr_model_status(configured_path)["installed"]:
            return configured_path
    if asr_model_status(local)["installed"]:
        return local
    if configured and Path(configured).exists():
        return Path(configured)
    return local


def _model_dir_complete(path: Path) -> bool:
    try:
        return all(
            (path / name).is_file()
            and (path / name).stat().st_size > 0
            for name in MODEL_REQUIRED_FILES
        )
    except OSError:
        return False


def _resolve_model_dir(model_path: Path) -> tuple[bool, Path | None]:
    path = Path(model_path)
    snapshots = path / "snapshots"
    if snapshots.is_dir():
        dirs = sorted(item for item in snapshots.iterdir() if item.is_dir())
        for item in reversed(dirs):
            if _model_dir_complete(item):
                return True, item
    if path.is_dir() and _model_dir_complete(path):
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


def modelscope_file_url(
    model_id: str, file_path: str, revision: str = MODELSCOPE_REVISION
) -> str:
    repo = urllib.parse.quote(str(model_id).strip(), safe="/")
    revision_text = urllib.parse.quote(str(revision), safe="")
    file_text = urllib.parse.quote(str(file_path), safe="/")
    return (
        f"https://modelscope.cn/api/v1/models/{repo}/repo"
        f"?Revision={revision_text}&FilePath={file_text}"
    )


def _list_modelscope_files(
    model_id: str, revision: str = MODELSCOPE_REVISION, timeout: float = 20.0
) -> list[dict]:
    repo = urllib.parse.quote(str(model_id).strip(), safe="/")
    rev = urllib.parse.quote(str(revision), safe="")
    url = (
        f"https://modelscope.cn/api/v1/models/{repo}/repo/files"
        f"?Revision={rev}&Recursive=true"
    )
    request = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0 BiliLiveAutoTL"}
    )
    try:
        with _DIRECT_OPENER.open(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError, urllib.error.URLError) as exc:
        raise AsrSetupError(f"获取 ModelScope 文件列表失败: {exc}") from exc
    if not isinstance(payload, dict):
        raise AsrSetupError("ModelScope 文件列表格式错误")
    try:
        code = int(payload.get("Code") or 0)
    except (TypeError, ValueError):
        code = 0
    if code != 200:
        raise AsrSetupError(
            f"ModelScope 文件列表返回异常: {payload.get('Message') or code}"
        )
    data = payload.get("Data")
    raw_files = data.get("Files") if isinstance(data, dict) else None
    files: list[dict] = []
    for item in raw_files or []:
        if not isinstance(item, dict) or item.get("Type") != "blob":
            continue
        path = str(item.get("Path") or item.get("Name") or "").strip()
        if not path or ".." in Path(path).parts or "\\" in path:
            continue
        try:
            size = max(0, int(item.get("Size") or 0))
        except (TypeError, ValueError):
            size = 0
        sha256 = str(item.get("Sha256") or "").strip().lower()
        files.append({"path": path, "size": size, "sha256": sha256})
    if not files:
        raise AsrSetupError("ModelScope 没有返回可下载的模型文件")
    return files


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _existing_file_ok(
    path: Path, expected_size: int, expected_sha256: str
) -> bool:
    try:
        if expected_size and path.stat().st_size != expected_size:
            return False
    except OSError:
        return False
    if expected_sha256:
        try:
            return _hash_file(path) == expected_sha256
        except OSError:
            return False
    return True


def _download_http_file(
    url: str,
    dest: Path,
    *,
    expected_size: int = 0,
    expected_sha256: str = "",
    on_stats=None,
    timeout: float = 60.0,
    chunk_size: int = 256 * 1024,
) -> Path:
    """用标准库下载单个模型文件，支持断点续传、校验和进度统计。"""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    expected_size = max(0, int(expected_size or 0))
    expected_sha = str(expected_sha256 or "").strip().lower()
    existing = part.stat().st_size if part.is_file() else 0
    if expected_size and existing > expected_size:
        part.unlink(missing_ok=True)
        existing = 0

    started = time.monotonic()
    last_emit = [0.0]
    start_done = existing
    done = existing
    total = expected_size or None

    def emit(force: bool = False) -> None:
        if on_stats is None:
            return
        now = time.monotonic()
        if not force and now - last_emit[0] < 0.5:
            return
        last_emit[0] = now
        elapsed = max(0.001, now - started)
        speed = max(0, done - start_done) / elapsed
        remaining = max(0, (total or 0) - done)
        eta = remaining / speed if speed > 0 and total else 0.0
        on_stats(done, total or 0, speed, eta)

    try:
        skip_network = bool(expected_size and existing == expected_size)
        if not skip_network:
            headers = {"User-Agent": "Mozilla/5.0 BiliLiveAutoTL"}
            if existing > 0:
                headers["Range"] = f"bytes={existing}-"
            request = urllib.request.Request(url, headers=headers)
            with _DIRECT_OPENER.open(request, timeout=timeout) as response:
                status = getattr(response, "status", 200)
                if existing > 0 and status == 206:
                    mode = "ab"
                else:
                    mode = "wb"
                    existing = 0
                    start_done = 0
                    done = 0
                if total is None:
                    length = response.headers.get("Content-Length")
                    if length and str(length).isdigit():
                        total = int(length) + (existing if mode == "ab" else 0)
                with part.open(mode) as handle:
                    while True:
                        chunk = response.read(chunk_size)
                        if not chunk:
                            break
                        handle.write(chunk)
                        done += len(chunk)
                        emit()
            emit(True)

        actual = part.stat().st_size if part.is_file() else 0
        if expected_size and actual != expected_size:
            part.unlink(missing_ok=True)
            raise AsrSetupError(
                f"{dest.name} 大小不符：期望 {expected_size}，实际 {actual}"
            )
        if expected_sha and _hash_file(part) != expected_sha:
            part.unlink(missing_ok=True)
            raise AsrSetupError(f"{dest.name} SHA256 校验失败")
        part.replace(dest)
        return dest
    except AsrSetupError:
        raise
    except (OSError, urllib.error.URLError, ValueError) as exc:
        raise AsrSetupError(f"下载 {dest.name} 失败: {exc}") from exc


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
    python: list[str] | None = None,
    model_id: str = DEFAULT_MODEL_ID,
    downloader=None,
    file_lister=None,
    file_downloader=None,
    on_file=None,
    on_stats=None,
) -> Path:
    base = Path(root or ROOT)
    cache_dir = base / "data" / "models"
    cache_dir.mkdir(parents=True, exist_ok=True)
    model_path = default_model_path(base, model_id)
    if downloader is not None:
        downloader(model_id, cache_dir, python or [])
    else:
        lister = file_lister or _list_modelscope_files
        download_file = file_downloader or _download_http_file
        files = lister(model_id)
        model_path.mkdir(parents=True, exist_ok=True)
        for item in files:
            relative = Path(str(item["path"]))
            dest = model_path / relative
            size = int(item.get("size") or 0)
            sha256 = str(item.get("sha256") or "").strip().lower()
            if dest.is_file() and _existing_file_ok(dest, size, sha256):
                if on_file is not None:
                    on_file(relative.as_posix(), True)
                continue
            if on_file is not None:
                on_file(relative.as_posix(), False)
            download_file(
                modelscope_file_url(model_id, relative.as_posix()),
                dest,
                expected_size=size,
                expected_sha256=sha256,
                on_stats=on_stats,
            )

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
