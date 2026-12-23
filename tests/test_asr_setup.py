# -*- coding: utf-8 -*-
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from src import asr_setup


class FakeRunner:
    def __init__(self):
        self.calls = []

    def __call__(self, cmd, **kwargs):
        self.calls.append((list(cmd), kwargs))
        if "venv" in cmd:
            venv_dir = Path(cmd[-1])
            python = asr_setup.venv_python(venv_dir)
            python.parent.mkdir(parents=True, exist_ok=True)
            python.write_bytes(b"")
        return SimpleNamespace(returncode=0, stdout="", stderr="")


def make_runtime(root: Path, flavor: str = "cuda") -> Path:
    rel = "data/asr-venv/Scripts/python.exe"
    python = root / rel
    python.parent.mkdir(parents=True, exist_ok=True)
    python.write_bytes(b"")
    site = root / "data" / "asr-venv" / "Lib" / "site-packages"
    (site / "torch").mkdir(parents=True, exist_ok=True)
    (site / "torch" / "version.py").write_text(
        "__version__ = '2.8.0+cpu'\n", encoding="utf-8"
    )
    (site / "funasr").mkdir(parents=True, exist_ok=True)
    (site / "funasr" / "__init__.py").write_text("", encoding="utf-8")
    runtime = root / "data" / "runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    (runtime / "asr.json").write_text(
        json.dumps({"flavor": flavor, "python": rel}), encoding="utf-8"
    )
    return python


def make_model_dir(path: Path, content: bytes = b"weights") -> Path:
    path.mkdir(parents=True, exist_ok=True)
    for name in asr_setup.MODEL_REQUIRED_FILES:
        (path / name).write_bytes(content)
    return path


def test_detect_nvidia_gpus(monkeypatch):
    monkeypatch.setattr(
        asr_setup.shutil,
        "which",
        lambda name: "nvidia-smi" if name == "nvidia-smi" else None,
    )

    def runner(cmd, **kwargs):
        return SimpleNamespace(
            returncode=0,
            stdout="NVIDIA GeForce RTX 3060, 12288 MiB\n",
            stderr="",
        )

    assert asr_setup.detect_nvidia_gpus(runner) == [
        "NVIDIA GeForce RTX 3060, 12288 MiB"
    ]


def test_detect_nvidia_gpus_without_smi(monkeypatch):
    monkeypatch.setattr(asr_setup.shutil, "which", lambda name: None)
    assert asr_setup.detect_nvidia_gpus() == []


def test_venv_python_uses_scripts_on_windows(tmp_path):
    path = asr_setup.venv_python(tmp_path / "asr-venv")
    assert path.name.lower() == "python.exe" or path.name == "python"


def test_python_candidates_prefers_managed(tmp_path):
    managed = asr_setup.managed_python(tmp_path)
    managed.parent.mkdir(parents=True)
    managed.write_bytes(b"")
    candidates = asr_setup.python_candidates(tmp_path)
    assert candidates[0] == [str(managed)]


def test_install_asr_runtime_creates_venv_and_writes_state(tmp_path):
    root = tmp_path
    runner = FakeRunner()
    python = asr_setup.ensure_asr_runtime(
        root,
        "cuda",
        python_cmd=[r"C:\Python312\python.exe"],
        runner=runner,
        verify=lambda _python: True,
    )

    assert python.exists()
    state = json.loads((root / "data" / "runtime" / "asr.json").read_text("utf-8"))
    assert state["flavor"] == "cuda"
    assert state["python"] == "data/asr-venv/Scripts/python.exe"
    assert len(state["requirements_hash"]) == 64
    commands = [" ".join(cmd) for cmd, _ in runner.calls]
    assert any("requirements-asr-cuda.txt" in cmd for cmd in commands)
    assert any(asr_setup.PIP_INDEX in cmd for cmd in commands)


def test_install_asr_runtime_cpu_uses_cpu_requirements(tmp_path):
    runner = FakeRunner()
    asr_setup.ensure_asr_runtime(
        tmp_path,
        "cpu",
        python_cmd=[r"C:\Python312\python.exe"],
        runner=runner,
        verify=lambda _python: True,
    )
    commands = [" ".join(cmd) for cmd, _ in runner.calls]
    assert any("requirements-asr-cpu.txt" in cmd for cmd in commands)


def test_install_vc_runtime_copies_bundled_dlls(tmp_path):
    if asr_setup.os.name != "nt":
        pytest.skip("Windows only")
    torch_lib = (
        tmp_path
        / "data"
        / "asr-venv"
        / "Lib"
        / "site-packages"
        / "torch"
        / "lib"
    )
    torch_lib.mkdir(parents=True)
    src = tmp_path / "assets" / "vc_runtime"
    src.mkdir(parents=True)
    for name in asr_setup.VC_RUNTIME_DLLS:
        (src / name).write_bytes(b"dll-" + name.encode())
    venv = tmp_path / "data" / "asr-venv"
    assert asr_setup.install_vc_runtime(tmp_path, venv) == 3
    assert (torch_lib / "msvcp140.dll").read_bytes() == b"dll-msvcp140.dll"
    assert asr_setup.install_vc_runtime(tmp_path, venv) == 0


def test_install_asr_runtime_can_stream_pip_output(tmp_path):
    runner = FakeRunner()
    asr_setup.ensure_asr_runtime(
        tmp_path,
        "cuda",
        python_cmd=[r"C:\Python312\python.exe"],
        runner=runner,
        verify=lambda _python: True,
        capture=False,
    )
    assert all("capture_output" not in kwargs for _, kwargs in runner.calls)


def test_install_asr_runtime_rejects_unknown_flavor(tmp_path):
    with pytest.raises(asr_setup.AsrSetupError):
        asr_setup.ensure_asr_runtime(
            tmp_path,
            "rocm",
            python_cmd=[r"C:\Python312\python.exe"],
            runner=FakeRunner(),
            verify=lambda _python: True,
        )


def test_install_asr_runtime_fails_when_verify_fails(tmp_path):
    with pytest.raises(asr_setup.AsrSetupError):
        asr_setup.ensure_asr_runtime(
            tmp_path,
            "cuda",
            python_cmd=[r"C:\Python312\python.exe"],
            runner=FakeRunner(),
            verify=lambda _python: False,
        )
    assert not (tmp_path / "data" / "runtime" / "asr.json").exists()


def test_asr_install_state_detects_external_python(tmp_path):
    python = tmp_path / "external" / "python.exe"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"")
    state = asr_setup.asr_install_state(
        tmp_path,
        {"asr": {"python_path": str(python)}},
    )
    assert state["external"] is True
    assert state["managed"] is False
    assert state["needs_install"] is False


def test_asr_install_state_managed(tmp_path):
    make_runtime(tmp_path, "cuda")
    state = asr_setup.asr_install_state(tmp_path, {})
    assert state["managed"] is True
    assert state["needs_install"] is False


def test_runtime_status_rejects_interrupted_install(tmp_path):
    python = tmp_path / "data" / "asr-venv" / "Scripts" / "python.exe"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"")
    status = asr_setup.asr_runtime_status(tmp_path)
    assert status["installed"] is False
    info = asr_setup.asr_runtime_info(tmp_path, {})
    assert info["source"] == "none"
    assert info["installed"] is False

    runtime = tmp_path / "data" / "runtime"
    runtime.mkdir(parents=True)
    (runtime / "asr.json").write_text(
        json.dumps({"flavor": "cpu", "python": "data/asr-venv/Scripts/python.exe"}),
        encoding="utf-8",
    )
    assert asr_setup.asr_runtime_status(tmp_path)["installed"] is False


def test_asr_paths_ignore_stale_external_defaults(tmp_path):
    stale_python = tmp_path / "stale-LiveTranslate" / "python.exe"
    stale_model = tmp_path / "stale-LiveTranslate" / "model"
    cfg = {
        "asr": {
            "python_path": str(stale_python),
            "model_path": str(stale_model),
        }
    }
    info = asr_setup.asr_runtime_info(tmp_path, cfg)
    assert info["installed"] is False
    assert info["source"] == "none"
    expected_python = tmp_path / "data" / "asr-venv" / "Scripts" / "python.exe"
    assert Path(info["python"]) == expected_python
    model_path = asr_setup.asr_model_path(tmp_path, cfg)
    assert model_path == tmp_path / "data" / "models" / "iic--SenseVoiceSmall"


def test_asr_paths_prefer_local_managed_runtime_and_model(tmp_path):
    venv_python = make_runtime(tmp_path, "cpu")
    model_dir = make_model_dir(
        tmp_path / "data" / "models" / "iic--SenseVoiceSmall"
    )
    cfg = {
        "asr": {
            "python_path": str(tmp_path / "stale-LiveTranslate" / "python.exe"),
            "model_path": str(tmp_path / "stale-LiveTranslate" / "model"),
        }
    }
    info = asr_setup.asr_runtime_info(tmp_path, cfg)
    assert info["source"] == "managed"
    assert info["python"] == str(venv_python)
    assert info["flavor"] == "cpu"
    assert asr_setup.asr_model_path(tmp_path, cfg) == model_dir


def test_runtime_status_reads_state(tmp_path):
    venv_python = make_runtime(tmp_path, "cuda")
    status = asr_setup.asr_runtime_status(tmp_path)
    assert status["installed"] is True
    assert status["flavor"] == "cuda"
    assert status["python"] == str(venv_python)


def test_model_status_detects_snapshot(tmp_path):
    model_root = tmp_path / "data" / "models"
    snapshot = model_root / "iic--SenseVoiceSmall" / "snapshots" / "abc"
    make_model_dir(snapshot, b"xx")

    status = asr_setup.asr_model_status(
        model_root / "iic--SenseVoiceSmall"
    )
    assert status["installed"] is True
    assert status["snapshot"] == str(snapshot)
    assert status["size_bytes"] == 10


def test_model_status_rejects_interrupted_download(tmp_path):
    model = tmp_path / "data" / "models" / "iic--SenseVoiceSmall"
    model.mkdir(parents=True)
    (model / "config.yaml").write_text("model: SenseVoiceSmall\n", encoding="utf-8")
    (model / "model.pt.part").write_bytes(b"partial")
    assert asr_setup.asr_model_status(model)["installed"] is False
    (model / "model.pt").write_bytes(b"weights")
    assert asr_setup.asr_model_status(model)["installed"] is False


def test_model_status_missing(tmp_path):
    status = asr_setup.asr_model_status(tmp_path / "nope")
    assert status["installed"] is False
    assert status["size_bytes"] == 0


def test_download_asr_model_creates_snapshot(tmp_path):
    def fake_download(model_id, cache_dir, python):
        snapshot = Path(cache_dir) / "iic--SenseVoiceSmall" / "snapshots" / "abc"
        snapshot.mkdir(parents=True)
        for name in asr_setup.MODEL_REQUIRED_FILES:
            data = b"xxx" if name == "model.pt" else b"x"
            (snapshot / name).write_bytes(data)
        return snapshot

    model_path = asr_setup.download_asr_model(
        tmp_path,
        python=[r"C:\asr-venv\Scripts\python.exe"],
        downloader=fake_download,
    )

    assert model_path.name == "iic--SenseVoiceSmall"
    status = asr_setup.asr_model_status(model_path)
    assert status["installed"] is True
    assert status["size_bytes"] == 7


def test_download_asr_model_direct_files_without_asr_python(tmp_path):
    contents = {
        name: (b"weights" if name == "model.pt" else b"conf")
        for name in asr_setup.MODEL_REQUIRED_FILES
    }
    files = [
        {
            "path": name,
            "size": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
        }
        for name, content in contents.items()
    ]
    calls = []

    def downloader(url, dest, **kwargs):
        calls.append((url, dest, kwargs))
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(contents[dest.name])
        return dest

    model_path = asr_setup.download_asr_model(
        tmp_path,
        file_lister=lambda model_id: files,
        file_downloader=downloader,
    )

    assert model_path == tmp_path / "data" / "models" / "iic--SenseVoiceSmall"
    assert len(calls) == len(contents)
    urls = [call[0] for call in calls]
    assert all("iic/SenseVoiceSmall/repo" in url for url in urls)
    model_call = next(call for call in calls if "FilePath=model.pt" in call[0])
    assert model_call[2]["expected_size"] == 7
    assert (
        model_call[2]["expected_sha256"]
        == hashlib.sha256(b"weights").hexdigest()
    )
    status = asr_setup.asr_model_status(model_path)
    assert status["installed"] is True
    assert status["size_bytes"] == sum(len(v) for v in contents.values())


def test_download_asr_model_skips_existing_verified_files(tmp_path):
    model_dir = make_model_dir(
        tmp_path / "data" / "models" / "iic--SenseVoiceSmall"
    )
    content = b"weights"
    (model_dir / "model.pt").write_bytes(content)
    files = [
        {
            "path": "model.pt",
            "size": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
        }
    ]
    seen = []
    model_path = asr_setup.download_asr_model(
        tmp_path,
        file_lister=lambda _model_id: files,
        file_downloader=lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("不应重新下载")
        ),
        on_file=lambda path, skipped: seen.append((path, skipped)),
    )
    assert model_path == model_dir
    assert seen == [("model.pt", True)]


def test_download_http_file_verifies_sha_and_replaces(monkeypatch, tmp_path):
    payload = b"model-bytes" * 100
    seen_requests = []

    class Response:
        status = 200
        headers = {"Content-Length": str(len(payload))}

        def __init__(self):
            self._data = payload
            self._offset = 0

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self, size):
            chunk = self._data[self._offset : self._offset + size]
            self._offset += len(chunk)
            return chunk

    class Opener:
        def open(self, request, timeout=None):
            seen_requests.append(request)
            return Response()

    monkeypatch.setattr(asr_setup, "_DIRECT_OPENER", Opener())
    stats = []
    dest = tmp_path / "file.bin"
    result = asr_setup._download_http_file(
        "https://modelscope.cn/example",
        dest,
        expected_size=len(payload),
        expected_sha256=hashlib.sha256(payload).hexdigest(),
        on_stats=lambda *args: stats.append(args),
    )
    assert result == dest
    assert dest.read_bytes() == payload
    assert seen_requests
    assert stats
    with pytest.raises(asr_setup.AsrSetupError):
        asr_setup._download_http_file(
            "https://modelscope.cn/example",
            tmp_path / "bad.bin",
            expected_size=len(payload),
            expected_sha256="0" * 64,
        )
    assert not (tmp_path / "bad.bin").exists()


def test_update_config_asr_paths(tmp_path):
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps({"asr": {"device": "cuda:0"}, "room_id": 1}),
        encoding="utf-8",
    )
    asr_setup.update_config_asr_paths(
        config_path,
        python_path=tmp_path / "asr-venv" / "Scripts" / "python.exe",
        model_path=tmp_path / "models" / "SenseVoiceSmall",
    )
    data = json.loads(config_path.read_text(encoding="utf-8"))
    assert data["asr"]["device"] == "cuda:0"
    assert data["asr"]["python_path"].endswith("python.exe")
    assert data["asr"]["model_path"].endswith("SenseVoiceSmall")
    assert data["room_id"] == 1


def test_requirements_files_exist():
    root = Path(__file__).resolve().parents[1]
    for name in (
        "requirements-asr.txt",
        "requirements-asr-cuda.txt",
        "requirements-asr-cpu.txt",
    ):
        assert (root / name).is_file()
