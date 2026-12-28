# -*- coding: utf-8 -*-
"""构建 Windows 安装包 payload 并调用 Inno Setup。"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

BUILD = ROOT / "build"
DIST = ROOT / "dist"
DEFAULT_PYTHON = Path(r"C:\Program Files\Python312")
SEED_GLOSSARY = "21399689术语表.txt"
ROOT_PYTHON_FILES = (
    "python.exe",
    "pythonw.exe",
    "python3.dll",
    "python312.dll",
    "vcruntime140.dll",
    "vcruntime140_1.dll",
    "LICENSE.txt",
)
LIB_IGNORE = (
    "site-packages",
    "test",
    "tests",
    "idlelib",
    "turtledemo",
    "__pycache__",
    "*.pyc",
)

from packaging.installer.install_core import (  # noqa: E402
    CODE_ENTRIES,
    _copy_tree,
    _expand,
)

_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache")
# manual/ 只放 GitHub，不随安装包分发。
MANUAL_SKIP = ("manual",)


def copy_python_runtime(src: Path, dest: Path) -> None:
    src = Path(src)
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    for name in ROOT_PYTHON_FILES:
        source = src / name
        if source.is_file():
            shutil.copy2(source, dest / name)
    for dirname in ("DLLs",):
        source = src / dirname
        if source.is_dir():
            shutil.copytree(
                source,
                dest / dirname,
                dirs_exist_ok=True,
                ignore=_IGNORE,
            )
    lib = src / "Lib"
    if lib.is_dir():
        shutil.copytree(
            lib,
            dest / "Lib",
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns(*LIB_IGNORE),
        )
    tcl = src / "tcl"
    if tcl.is_dir():
        shutil.copytree(
            tcl, dest / "tcl", dirs_exist_ok=True, ignore=_IGNORE
        )
    if not (dest / "python.exe").is_file():
        raise SystemExit(f"Python 运行时缺少 python.exe：{src}")


def _seed_glossary(root: Path) -> bytes | None:
    """git 仓库只用 HEAD 的种子，绝不把用户未提交的本地术语表打进安装包。"""
    root = Path(root)
    try:
        repo = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--is-inside-work-tree"],
            capture_output=True,
            text=True,
            check=True,
        )
        is_repo = repo.stdout.strip().lower() == "true"
    except Exception:
        is_repo = False
    if is_repo:
        try:
            result = subprocess.run(
                ["git", "-C", str(root), "show", f"HEAD:{SEED_GLOSSARY}"],
                capture_output=True,
                check=True,
            )
            if result.returncode == 0 and result.stdout:
                return result.stdout
        except Exception:
            pass
        return None
    seed = root / SEED_GLOSSARY
    if seed.is_file():
        return seed.read_bytes()
    return None


def collect_code(root: Path, dest: Path) -> None:
    root = Path(root)
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    for entry in CODE_ENTRIES:
        for source in _expand(root, (entry,)):
            if source.is_dir() and source.name in MANUAL_SKIP:
                continue
            _copy_tree(source, dest / source.name)
    seed = _seed_glossary(root)
    if seed is not None:
        (dest / SEED_GLOSSARY).write_bytes(seed)


def build_wheelhouse(
    python: Path, requirements: Path, dest: Path,
    runner=subprocess.run,
) -> None:
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    runner(
        [
            str(python),
            "-m",
            "pip",
            "wheel",
            "-r",
            str(requirements),
            "-w",
            str(dest),
        ],
        check=True,
    )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_iscc() -> Path | None:
    env = str(os.environ.get("ISCC") or "").strip()
    if env and Path(env).is_file():
        return Path(env)
    found = shutil.which("ISCC.exe") or shutil.which("iscc")
    if found:
        return Path(found)
    for base in (
        os.environ.get("ProgramFiles(x86)"),
        os.environ.get("ProgramFiles"),
    ):
        if not base:
            continue
        candidate = Path(base) / "Inno Setup 6" / "ISCC.exe"
        if candidate.is_file():
            return candidate
    return None


def build(
    version: str | None = None,
    python_dir: Path | None = None,
    skip_wheelhouse: bool = False,
    build_setup: bool = True,
) -> Path:
    version = (
        version
        or (ROOT / "VERSION").read_text(encoding="utf-8-sig").strip()
    )
    for model_name in (
        "gtcrn_simple.onnx",
        "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx",
    ):
        model_file = ROOT / "assets" / "voice_filter" / model_name
        if not model_file.is_file():
            raise SystemExit(
                f"缺少内置音色过滤模型：{model_file}\n"
                "打包前请先运行一次：python tools/prepare_voice_models.py"
            )
    payload = BUILD / "payload"
    if payload.exists():
        shutil.rmtree(payload)
    payload.mkdir(parents=True)
    collect_code(ROOT, payload / "code")
    (payload / "code" / "VERSION").write_text(
        version + "\n", encoding="utf-8"
    )
    copy_python_runtime(
        python_dir or DEFAULT_PYTHON, payload / "python"
    )
    python_exe = payload / "python" / "python.exe"
    version_result = subprocess.run(
        [
            str(python_exe),
            "-c",
            "import sys; print("
            "f'{sys.version_info.major}.{sys.version_info.minor}."
            "{sys.version_info.micro}')",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    runtime_version = version_result.stdout.strip()
    build_version = (
        f"{sys.version_info.major}.{sys.version_info.minor}."
        f"{sys.version_info.micro}"
    )
    if runtime_version != build_version:
        raise SystemExit(
            f"构建 Python（{build_version}）与自带 Python"
            f"（{runtime_version}）版本不一致"
        )
    (payload / "python" / "VERSION").write_text(
        runtime_version + "\n", encoding="utf-8"
    )
    if not skip_wheelhouse:
        build_wheelhouse(
            Path(sys.executable),
            ROOT / "requirements.txt",
            payload / "wheelhouse",
        )
        if not any((payload / "wheelhouse").iterdir()):
            raise SystemExit("wheelhouse 为空，无法离线安装依赖")

    installer = payload / "installer"
    installer.mkdir(parents=True)
    shutil.copy2(
        ROOT / "packaging" / "installer" / "installer_gui.py",
        installer / "installer_gui.py",
    )
    shutil.copytree(
        ROOT / "packaging",
        installer / "packaging",
        dirs_exist_ok=True,
        ignore=_IGNORE,
    )

    if build_setup:
        iscc = find_iscc()
        if iscc is None:
            raise SystemExit(
                "找不到 ISCC.exe，请安装 Inno Setup 6 或设置 ISCC 环境变量"
            )
        DIST.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                str(iscc),
                f"/DAppVersion={version}",
                f"/DPayloadDir={payload}",
                str(ROOT / "packaging" / "installer.iss"),
            ],
            cwd=str(ROOT),
            check=True,
        )
        setup = DIST / f"BiliLiveAutoTL-Setup-{version}.exe"
        if setup.is_file():
            (setup.with_name(setup.name + ".sha256")).write_text(
                f"{sha256_file(setup)}  {setup.name}\n",
                encoding="utf-8",
            )
    return payload


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--version")
    parser.add_argument("--python-dir")
    parser.add_argument("--no-wheelhouse", action="store_true")
    parser.add_argument("--no-inno", action="store_true")
    parser.add_argument("--skip-tests", action="store_true")
    args = parser.parse_args()
    if not args.skip_tests:
        subprocess.run(
            [sys.executable, "-m", "pytest", "-q"],
            cwd=str(ROOT),
            check=True,
        )
    payload = build(
        version=args.version,
        python_dir=Path(args.python_dir) if args.python_dir else None,
        skip_wheelhouse=args.no_wheelhouse,
        build_setup=not args.no_inno,
    )
    print(f"payload: {payload}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
