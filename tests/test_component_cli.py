# -*- coding: utf-8 -*-
from pathlib import Path
from types import SimpleNamespace

from tools import components as components_cli
from tools import ollama_setup, python_setup
from tools import asr_setup as asr_cli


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


def test_asr_model_cli_downloads_without_runtime_python(monkeypatch, tmp_path):
    calls = []

    def fake_download(root, **kwargs):
        calls.append(("download", root, kwargs))
        return tmp_path / "data" / "models" / "iic--SenseVoiceSmall"

    monkeypatch.setattr(asr_cli, "ROOT", tmp_path)
    monkeypatch.setattr(asr_cli, "download_asr_model", fake_download)
    monkeypatch.setattr(
        asr_cli,
        "update_config_asr_paths",
        lambda *args, **kwargs: calls.append(("config", args, kwargs)),
    )
    code = asr_cli.cmd_download_model(
        SimpleNamespace(model="iic/SenseVoiceSmall")
    )
    assert code == 0
    kind, root, kwargs = calls[0]
    assert kind == "download"
    assert root == tmp_path
    assert callable(kwargs["on_file"])
    assert callable(kwargs["on_stats"])
    assert calls[1][0] == "config"


def test_ffmpeg_cli_passes_mirror_and_parallel(monkeypatch):
    calls = []

    def fake_download(url, dest, **kwargs):
        dest.write_bytes(b"x")
        calls.append((url, kwargs))
        return dest

    monkeypatch.setattr(components_cli, "download_to_file", fake_download)
    monkeypatch.setattr(
        components_cli,
        "extract_ffmpeg_executable",
        lambda archive, dest: dest.write_bytes(b"x") or dest,
    )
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


def test_ollama_pull_adds_local_scheme(monkeypatch, tmp_path, capsys):
    import shutil

    from src.model_schemes import LOCAL_API_BASE, load_scheme_store

    root = Path(__file__).resolve().parents[1]
    shutil.copy(root / "models.json", tmp_path / "models.json")
    monkeypatch.setattr(ollama_setup, "ROOT", tmp_path)
    calls = []
    monkeypatch.setattr(
        ollama_setup, "find_ollama", lambda *a, **k: "ollama.exe"
    )
    monkeypatch.setattr(
        ollama_setup, "load_model_catalog", lambda *a, **k: []
    )
    monkeypatch.setattr(
        ollama_setup,
        "ensure_model",
        lambda *a, **k: calls.append("pull") or "qwen3:8b",
    )
    monkeypatch.setattr(
        ollama_setup,
        "update_config_ollama",
        lambda *a, **k: calls.append("config"),
    )

    code = ollama_setup.cmd_pull(
        SimpleNamespace(
            model="qwen3:8b", exe=None, models_dir=str(tmp_path / "models")
        )
    )

    assert code == 0
    assert calls == ["pull", "config"]
    store = load_scheme_store(tmp_path)
    scheme = next(
        item for item in store["schemes"] if item["model"] == "qwen3:8b"
    )
    assert scheme["name"] == "本地 Qwen3 8B"
    assert scheme["type"] == "ollama"
    assert scheme["api_base"] == LOCAL_API_BASE
    assert "已自动添加翻译方案" in capsys.readouterr().out
