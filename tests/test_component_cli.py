# -*- coding: utf-8 -*-
from pathlib import Path
from types import SimpleNamespace

from tools import components as components_cli
from tools import ollama_setup, python_setup


def test_python_cli_passes_mirror_and_parallel(monkeypatch):
    calls = []

    def fake_download(url, dest, **kwargs):
        dest.write_bytes(b"x")
        calls.append((url, kwargs))
        return dest

    monkeypatch.setattr(python_setup, "download_to_file", fake_download)
    monkeypatch.setattr(
        python_setup, "install_python", lambda *args, **kwargs: Path("python.exe")
    )

    code = python_setup.cmd_install(
        SimpleNamespace(url=None, sha256=None, size=None)
    )

    assert code == 0
    kwargs = calls[0][1]
    assert kwargs["connections"] == 4
    assert kwargs["resume"] is True
    assert "python.org" in kwargs["mirrors"]


def test_ollama_cli_passes_mirror_and_parallel(monkeypatch):
    calls = []

    def fake_download(url, dest, **kwargs):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"x")
        calls.append((url, kwargs))
        return dest

    monkeypatch.setattr(ollama_setup, "download_to_file", fake_download)
    monkeypatch.setattr(
        ollama_setup,
        "install_ollama",
        lambda *args, **kwargs: Path("ollama.exe"),
    )
    monkeypatch.setattr(
        ollama_setup, "update_config_ollama", lambda *args, **kwargs: None
    )

    code = ollama_setup.cmd_install(SimpleNamespace())

    assert code == 0
    kwargs = calls[0][1]
    assert kwargs["connections"] == 4
    assert kwargs["resume"] is True
    assert "gh-proxy.com" in kwargs["mirrors"]


def test_ffmpeg_cli_passes_mirror_and_parallel(monkeypatch):
    calls = []

    def fake_download(url, dest, **kwargs):
        dest.write_bytes(b"x")
        calls.append((url, kwargs))
        return dest

    monkeypatch.setattr(components_cli, "download_to_file", fake_download)
    monkeypatch.setattr(
        components_cli,
        "install_ffmpeg",
        lambda *args, **kwargs: Path("ffmpeg.exe"),
    )

    args = SimpleNamespace(
        url="https://example.com/ffmpeg.zip",
        version="9.0.2",
        sha256="",
        size=0,
        mirror=["https://mirror.example/ffmpeg.zip"],
    )
    code = components_cli.cmd_install(args)

    assert code == 0
    kwargs = calls[0][1]
    assert kwargs["connections"] == 4
    assert kwargs["resume"] is True
    assert kwargs["mirrors"] == ["https://mirror.example/ffmpeg.zip"]
