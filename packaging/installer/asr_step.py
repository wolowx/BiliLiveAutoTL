# -*- coding: utf-8 -*-
"""安装器里的可选 ASR 步骤：安装运行时、下载模型、取消清理。"""

from __future__ import annotations

import codecs
import hashlib
import json
import os
import queue
import shutil
import subprocess
import threading
import time
from pathlib import Path

from packaging.installer.install_core import InstallerError

ASR_VENV = Path("data") / "asr-venv"
MODEL_RELATIVE = Path("data") / "models" / "iic--SenseVoiceSmall"
STATE_RELATIVE = Path("data") / "runtime" / "asr.json"
MODEL_REQUIRED_FILES = (
    "model.pt",
    "config.yaml",
    "tokens.json",
    "am.mvn",
    "chn_jpn_yue_eng_ko_spectok.bpe.model",
)


def _paths(target: Path) -> tuple[Path, ...]:
    target = Path(target)
    return (
        target / ASR_VENV,
        target / MODEL_RELATIVE,
        target / STATE_RELATIVE,
    )


def asr_installed(target: Path) -> bool:
    target = Path(target)
    if os.name == "nt":
        python = target / ASR_VENV / "Scripts" / "python.exe"
    else:
        python = target / ASR_VENV / "bin" / "python"
    return python.is_file() and (target / MODEL_RELATIVE).is_dir()


def _read_state(target: Path) -> dict:
    try:
        data = json.loads(
            (Path(target) / STATE_RELATIVE).read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _detect_flavor(target: Path, state: dict) -> str:
    flavor = str(state.get("flavor") or "").strip().lower()
    if flavor in ("cpu", "cuda"):
        return flavor
    site = Path(target) / ASR_VENV / "Lib" / "site-packages"
    version_file = site / "torch" / "version.py"
    try:
        text = version_file.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        text = ""
    if "+cpu" in text:
        return "cpu"
    if "+cu" in text:
        return "cuda"
    return ""


def _model_dir_complete(path: Path) -> bool:
    try:
        return all(
            (path / name).is_file()
            and (path / name).stat().st_size > 0
            for name in MODEL_REQUIRED_FILES
        )
    except OSError:
        return False


def _model_installed(target: Path) -> bool:
    model = Path(target) / MODEL_RELATIVE
    snapshots = model / "snapshots"
    if snapshots.is_dir():
        for item in snapshots.iterdir():
            if item.is_dir() and _model_dir_complete(item):
                return True
    return _model_dir_complete(model)


def asr_runtime_needs_update(target: Path) -> tuple[bool, str, str]:
    """比较已安装 ASR 运行时的依赖版本与安装包内是否一致。

    返回 (是否需要更新, flavor, 原因)。旧版本安装没有记录依赖哈希，会触发
    一次自动更新，把有 DLL 兼容问题的 PyTorch 2.9.x 降级到固定版本。
    """
    target = Path(target)
    if not asr_installed(target):
        return False, "auto", ""
    state = _read_state(target)
    flavor = _detect_flavor(target, state)
    if not flavor:
        return True, "auto", "无法识别已安装的 PyTorch 版本"
    if flavor == "cuda" and shutil.which("nvidia-smi") is None:
        flavor = "cpu"
    requirements = target / f"requirements-asr-{flavor}.txt"
    if not requirements.is_file():
        return False, flavor, ""
    expected = hashlib.sha256(requirements.read_bytes()).hexdigest()
    installed = str(state.get("requirements_hash") or "").strip().lower()
    if installed and installed == expected:
        return False, flavor, ""
    if not installed:
        return True, flavor, "旧版 ASR 依赖需要升级到兼容的 PyTorch 2.8.0"
    return True, flavor, "ASR 依赖版本已变化"


def _remove(path: Path) -> None:
    for _ in range(10):
        try:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink(missing_ok=True)
            return
        except OSError:
            time.sleep(0.2)


def cleanup_partial(target: Path, preserve=()) -> None:
    """删除本次新产生的半成品；preserve 里的已有目录保持不动。"""
    preserved = {Path(item) for item in preserve}
    for path in _paths(target):
        if path in preserved:
            continue
        _remove(path)


def _terminate_tree(proc) -> None:
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            capture_output=True,
            check=False,
        )
    else:
        try:
            proc.terminate()
        except Exception:
            pass
    try:
        proc.wait(timeout=10)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
        try:
            proc.wait(timeout=5)
        except Exception:
            pass


def _iter_console_segments(chunks):
    """把输出流拆成普通行和 \\r 进度更新，尽早显示下载/安装进度。"""
    buffer = ""
    for chunk in chunks:
        buffer += chunk
        while True:
            cr = buffer.find("\r")
            lf = buffer.find("\n")
            positions = [pos for pos in (cr, lf) if pos >= 0]
            if not positions:
                break
            index = min(positions)
            segment = buffer[:index]
            terminator = buffer[index]
            buffer = buffer[index + 1 :]
            if terminator == "\r" and buffer.startswith("\n"):
                buffer = buffer[1:]
                kind = "line"
            elif terminator == "\r":
                kind = "progress"
            else:
                kind = "line"
            if segment.strip():
                yield kind, segment.rstrip()
    if buffer.strip():
        yield "line", buffer.rstrip()


def _iter_raw_chunks(stream):
    if stream is None:
        return
    fd = None
    try:
        fd = stream.fileno()
    except Exception:
        fd = None
    if fd is not None:
        decoder = codecs.getincrementaldecoder("utf-8")("replace")
        while True:
            chunk = os.read(fd, 4096)
            if not chunk:
                break
            text = decoder.decode(chunk)
            if text:
                yield text
        tail = decoder.decode(b"", final=True)
        if tail:
            yield tail
        return
    for item in stream:
        if isinstance(item, bytes):
            item = item.decode("utf-8", "replace")
        yield item


def _run_stream(cmd, target, on_line, cancel, popen, on_progress=None) -> bool:
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    proc = popen(
        cmd,
        cwd=str(target),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        bufsize=0,
        env=env,
    )
    lines: queue.Queue = queue.Queue()

    def reader() -> None:
        try:
            for kind, text in _iter_console_segments(
                _iter_raw_chunks(proc.stdout)
            ):
                lines.put((kind, text))
        finally:
            lines.put(None)

    threading.Thread(target=reader, daemon=True).start()
    while True:
        if cancel.is_set():
            _terminate_tree(proc)
            return False
        try:
            item = lines.get(timeout=0.2)
        except queue.Empty:
            continue
        if item is None:
            break
        kind, text = item
        if kind == "progress":
            if on_progress is not None:
                on_progress(text)
            else:
                on_line(text)
        else:
            on_line(text)
    if proc.wait() != 0:
        raise InstallerError(f"ASR 安装失败（code={proc.returncode}）")
    return True


def run_asr(
    target: Path,
    python: Path,
    on_line=lambda _line: None,
    cancel=None,
    popen=subprocess.Popen,
    flavor: str = "auto",
    on_progress=None,
) -> bool:
    target = Path(target)
    python = Path(python)
    if cancel is None:
        cancel = threading.Event()
    preserve = {path for path in _paths(target) if path.exists()}
    if cancel.is_set():
        cleanup_partial(target, preserve)
        return False

    commands = [
        [
            str(python),
            str(target / "tools" / "asr_setup.py"),
            "install",
            "--flavor",
            flavor,
            "--python",
            str(python),
        ],
    ]
    if not _model_installed(target):
        commands.append(
            [
                str(python),
                str(target / "tools" / "asr_setup.py"),
                "download-model",
            ]
        )
    try:
        for cmd in commands:
            if not _run_stream(
                cmd, target, on_line, cancel, popen, on_progress=on_progress
            ):
                cleanup_partial(target, preserve)
                return False
    except InstallerError:
        cleanup_partial(target, preserve)
        raise
    except Exception as exc:
        cleanup_partial(target, preserve)
        raise InstallerError(f"ASR 安装失败：{exc}") from exc
    return True
