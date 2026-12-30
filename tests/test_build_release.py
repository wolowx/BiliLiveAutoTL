# -*- coding: utf-8 -*-
from pathlib import Path

import pytest

from packaging.build_release import collect_code, copy_python_runtime


def test_copy_python_runtime_excludes_site_packages(tmp_path):
    src = tmp_path / "python"
    (src / "Lib" / "site-packages").mkdir(parents=True)
    (src / "Lib" / "site-packages" / "x.py").write_text("x")
    (src / "Lib" / "venv").mkdir()
    (src / "Lib" / "venv" / "__init__.py").write_text("venv")
    (src / "Lib" / "test").mkdir()
    (src / "Lib" / "test" / "x.py").write_text("test")
    (src / "DLLs").mkdir()
    (src / "DLLs" / "foo.dll").write_bytes(b"dll")
    (src / "tcl").mkdir()
    (src / "tcl" / "tk.tcl").write_text("tk")
    (src / "python.exe").write_bytes(b"exe")
    (src / "LICENSE.txt").write_text("license")

    dest = tmp_path / "dest"
    copy_python_runtime(src, dest)

    assert (dest / "python.exe").exists()
    assert (dest / "Lib" / "venv" / "__init__.py").exists()
    assert (dest / "DLLs" / "foo.dll").exists()
    assert (dest / "tcl" / "tk.tcl").exists()
    assert (dest / "LICENSE.txt").exists()
    assert not (dest / "Lib" / "site-packages").exists()
    assert not (dest / "Lib" / "test").exists()


def test_collect_code_excludes_user_data(tmp_path):
    root = tmp_path / "root"
    (root / "src").mkdir(parents=True)
    (root / "src" / "main.py").write_text("code")
    (root / "assets").mkdir()
    (root / "assets" / "app.ico").write_bytes(b"ico")
    (root / "data").mkdir()
    (root / "data" / "log.txt").write_text("data")
    (root / "config.json").write_text("user config")
    (root / "21399689术语表.txt").write_text("glossary")
    (root / "README.md").write_text("readme")
    (root / "manual").mkdir()
    (root / "manual" / "使用说明.md").write_text("manual")
    (root / "manual" / "更新日志.md").write_text("changelog")

    dest = tmp_path / "code"
    collect_code(root, dest)

    assert (dest / "src" / "main.py").exists()
    assert (dest / "assets" / "app.ico").exists()
    assert not (dest / "README.md").exists()
    assert (dest / "21399689术语表.txt").read_text() == "glossary"
    assert not (dest / "data").exists()
    assert not (dest / "config.json").exists()
    assert not (dest / "manual").exists()


def test_copy_python_runtime_requires_python_exe(tmp_path):
    src = tmp_path / "python"
    src.mkdir()
    with pytest.raises(SystemExit):
        copy_python_runtime(src, tmp_path / "dest")


def test_sha256_file(tmp_path):
    from packaging.build_release import sha256_file

    path = tmp_path / "x.bin"
    path.write_bytes(b"hello")
    assert sha256_file(path).startswith("2cf24dba")
