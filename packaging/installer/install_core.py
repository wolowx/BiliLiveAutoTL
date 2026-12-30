# -*- coding: utf-8 -*-
"""安装器核心：目录校验、文件锁、备份/恢复、payload 复制。

不依赖主程序的运行时代码，方便在安装器的自带 Python 下执行。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from pathlib import Path

CODE_ENTRIES = (
    "src",
    "tools",
    "assets",
    "manual",
    "*.bat",
    "requirements.txt",
    "requirements-asr.txt",
    "requirements-asr-cpu.txt",
    "requirements-asr-cuda.txt",
    "requirements-dev.txt",
    "VERSION",
    "models.json",
    "pytest.ini",
    "config.example.json",
    "用户设置.example.ini",
    "提示词.example.txt",
    "components.example.json",
)
# README.md 不再随安装包分发；升级/回滚时清理旧版本留下的副本。
LEGACY_CODE_FILES = ("README.md",)
USER_ENTRIES = (
    "data",
    "config.json",
    "用户设置.ini",
    "提示词.txt",
    "components.json",
    "backup",
)
CONFIG_FILES = (
    "config.json",
    "用户设置.ini",
    "提示词.txt",
    "components.json",
    "install.json",
)
GLOSSARY_GLOB = "*术语表.txt"
UPDATE_MARKER = "update_in_progress.json"
_IGNORE = shutil.ignore_patterns(
    "__pycache__", "*.pyc", ".pytest_cache"
)


class InstallerError(Exception):
    """可以直接展示给用户的安装错误。"""


def parse_version(text: str) -> tuple[int, ...]:
    parts = []
    for part in str(text or "").strip().split("."):
        match = re.match(r"\d+", part)
        parts.append(int(match.group(0)) if match else 0)
    while parts and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def compare_versions(a: str, b: str) -> int:
    left = parse_version(a)
    right = parse_version(b)
    length = max(len(left), len(right))
    left += (0,) * (length - len(left))
    right += (0,) * (length - len(right))
    return (left > right) - (left < right)


def requirements_hash(path: Path) -> str:
    path = Path(path)
    try:
        data = path.read_bytes()
    except OSError:
        return ""
    return hashlib.sha256(data).hexdigest()


def read_install_marker(base: Path) -> dict | None:
    try:
        data = json.loads(
            (Path(base) / "install.json").read_text(encoding="utf-8-sig")
        )
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_json(path: Path, data: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temp.replace(path)


def write_install_marker(base: Path, data: dict) -> None:
    base = Path(base)
    base.mkdir(parents=True, exist_ok=True)
    _write_json(base / "install.json", data)


def read_update_marker(base: Path) -> dict | None:
    try:
        data = json.loads(
            (Path(base) / UPDATE_MARKER).read_text(encoding="utf-8-sig")
        )
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_update_marker(base: Path, data: dict) -> None:
    _write_json(Path(base) / UPDATE_MARKER, data)


def clear_update_marker(base: Path) -> None:
    try:
        (Path(base) / UPDATE_MARKER).unlink()
    except FileNotFoundError:
        pass


def _check_writable(path: Path) -> None:
    test = Path(path) / ".autotl_write_test"
    try:
        test.write_text("", encoding="utf-8")
        test.unlink()
    except OSError as exc:
        raise InstallerError(f"目录不可写：{path}") from exc


def _ignored_target_entry(path: Path) -> bool:
    name = path.name.lower()
    if name == "_install":
        return True
    return name.startswith("unins") and name.endswith((".exe", ".dat"))


def validate_target(target: Path) -> None:
    target = Path(target)
    if target.exists() and not target.is_dir():
        raise InstallerError(f"目标不是目录：{target}")
    if target.exists():
        try:
            entries = [
                item
                for item in target.iterdir()
                if not _ignored_target_entry(item)
            ]
        except OSError as exc:
            raise InstallerError(f"无法读取安装目录：{exc}") from exc
        if entries and read_install_marker(target) is None:
            raise InstallerError(
                "请选择空目录，或已有的 BiliLiveAutoTL 安装目录"
            )
        _check_writable(target)
        return
    parent = target.parent
    while not parent.exists() and parent != parent.parent:
        parent = parent.parent
    _check_writable(parent)


def lock_held(path: Path) -> bool:
    path = Path(path)
    if os.name != "nt" or not path.exists():
        return False
    import msvcrt

    try:
        handle = open(path, "a+b")
    except FileNotFoundError:
        return False
    except OSError:
        return True
    try:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return True
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        return False
    except OSError:
        return True
    finally:
        handle.close()


def _expand(root: Path, entries) -> list[Path]:
    root = Path(root)
    found: list[Path] = []
    for entry in entries:
        if any(char in entry for char in "*?["):
            found.extend(sorted(root.glob(entry)))
        else:
            path = root / entry
            if path.exists():
                found.append(path)
    return found


def _remove_path(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)


def _remove_entries(root: Path, entries) -> None:
    for source in _expand(root, entries):
        _remove_path(source)


def cleanup_failed_install(target: Path) -> None:
    """首次安装失败时删掉本次复制的内容，保留 Inno 卸载器和用户数据。"""
    target = Path(target)
    _remove_entries(target, (*CODE_ENTRIES, *LEGACY_CODE_FILES, GLOSSARY_GLOB))
    for dirname in ("python", "wheelhouse", "installer", ".venv"):
        path = target / dirname
        if path.exists():
            _remove_path(path)


def _version_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig").strip()
    except OSError:
        return ""


def _copy_tree(source: Path, dest: Path) -> None:
    source = Path(source)
    dest = Path(dest)
    if source.is_dir():
        shutil.copytree(
            source, dest, dirs_exist_ok=True, ignore=_IGNORE
        )
    else:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, dest)


def _safe_version(version: str) -> str:
    text = re.sub(r'[<>:"/\\|?*]', "_", str(version or "")).strip()
    return text or "unknown"


def backup_current(target: Path, version: str) -> Path:
    target = Path(target)
    root = target / "backup"
    if root.exists():
        for child in root.iterdir():
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                child.unlink(missing_ok=True)
    dest = root / _safe_version(version)
    (dest / "code").mkdir(parents=True, exist_ok=True)
    (dest / "config").mkdir(parents=True, exist_ok=True)
    (dest / "venv").mkdir(parents=True, exist_ok=True)

    for source in _expand(target, CODE_ENTRIES):
        _copy_tree(source, dest / "code" / source.name)
    for name in CONFIG_FILES:
        source = target / name
        if source.is_file():
            shutil.copy2(source, dest / "config" / name)
    for glossary in target.glob(GLOSSARY_GLOB):
        shutil.copy2(glossary, dest / "config" / glossary.name)
    venv = target / ".venv"
    if venv.is_dir():
        _copy_tree(venv, dest / "venv")
    return dest


def restore_backup(target: Path, backup_dir: Path) -> None:
    target = Path(target)
    backup_dir = Path(backup_dir)
    if not backup_dir.is_dir():
        raise InstallerError(f"备份不存在：{backup_dir}")

    for source in _expand(target, CODE_ENTRIES):
        if source.is_dir():
            shutil.rmtree(source, ignore_errors=True)
        else:
            source.unlink(missing_ok=True)
    for name in LEGACY_CODE_FILES:
        (target / name).unlink(missing_ok=True)
    venv = target / ".venv"
    if venv.exists():
        shutil.rmtree(venv, ignore_errors=True)

    code = backup_dir / "code"
    if code.is_dir():
        for child in code.iterdir():
            _copy_tree(child, target / child.name)
    config = backup_dir / "config"
    if config.is_dir():
        for child in config.iterdir():
            shutil.copy2(child, target / child.name)
    venv_backup = backup_dir / "venv"
    if venv_backup.is_dir():
        _copy_tree(venv_backup, target / ".venv")


def copy_payload(
    payload: Path, target: Path, keep_existing: bool = True
) -> None:
    payload = Path(payload)
    target = Path(target)
    code = payload / "code"
    if not code.is_dir():
        raise InstallerError(f"payload 缺少 code 目录：{code}")
    target.mkdir(parents=True, exist_ok=True)

    _remove_entries(target, CODE_ENTRIES)
    for name in LEGACY_CODE_FILES:
        (target / name).unlink(missing_ok=True)
    for dirname in ("wheelhouse", "installer"):
        path = target / dirname
        if path.exists():
            _remove_path(path)
    src_python_version = _version_file(payload / "python" / "VERSION")
    dst_python_version = _version_file(target / "python" / "VERSION")
    if src_python_version and src_python_version != dst_python_version:
        path = target / "python"
        if path.exists():
            _remove_path(path)

    for entry in (*CODE_ENTRIES, GLOSSARY_GLOB):
        matches = _expand(code, (entry,))
        for source in matches:
            name = source.name
            if keep_existing and name in CONFIG_FILES:
                continue
            if (
                keep_existing
                and source.match(GLOSSARY_GLOB)
                and (target / name).exists()
            ):
                continue
            _copy_tree(source, target / name)

    for dirname in ("python", "wheelhouse", "installer"):
        source = payload / dirname
        if source.is_dir():
            _copy_tree(source, target / dirname)
