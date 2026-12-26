# -*- coding: utf-8 -*-
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from src import qwen_setup
from src.model_schemes import (
    load_scheme_store,
    save_scheme_store,
    ensure_scheme_store,
    normalize_scheme,
)
from src.qwen_setup import (
    QWEN4_API_BASE,
    QWEN4_MODEL_ID,
    QWEN4_SCHEME_ID,
    QWEN4_SCHEME_NAME,
    check_qwen4_hardware,
    choose_qwen4_install_dir,
    configure_qwen4,
    install_qwen4,
    qwen4_installed,
    qwen4_status,
    remove_qwen4,
    write_qwen4_profile,
)

ROOT = Path(__file__).resolve().parents[1]


def prepare_base(tmp_path, *, with_config=True):
    shutil.copy(ROOT / "config.example.json", tmp_path / "config.example.json")
    shutil.copy(
        ROOT / "用户设置.example.ini", tmp_path / "用户设置.example.ini"
    )
    shutil.copy(ROOT / "提示词.example.txt", tmp_path / "提示词.example.txt")
    if with_config:
        shutil.copy(ROOT / "config.example.json", tmp_path / "config.json")
        shutil.copy(
            ROOT / "用户设置.example.ini", tmp_path / "用户设置.ini"
        )
        shutil.copy(ROOT / "提示词.example.txt", tmp_path / "提示词.txt")


def _fake_qwen_install_files(root: Path):
    control = root / "strata" / "control"
    engine = root / "strata" / "engine"
    work = root / "work"
    pack = work / "pack-UD-IQ4_XS"
    model = root / "model"
    for folder in (control / "python", engine, pack / "tokenizer", model):
        folder.mkdir(parents=True, exist_ok=True)
    (control / "python" / "python.exe").write_bytes(b"py")
    (control / "strata.py").write_bytes(b"script")
    (engine / "strata.exe").write_bytes(b"exe")
    (model / qwen_setup.MODEL_SHARDS[0][0]).write_bytes(b"a")
    (model / qwen_setup.MODEL_SHARDS[1][0]).write_bytes(b"b")
    (work / "qwen4-trunk40.gguf").write_bytes(b"trunk")
    (pack / "dense.bin").write_bytes(b"dense")
    (pack / "tokenizer" / "tokenizer.json").write_text("{}", encoding="utf-8")
    (work / "expert-profile-40x256.bin").write_bytes(b"profile")
    (work / "strata-qwen4.json").write_text("{}", encoding="utf-8")


def test_hardware_check_accepts_32gb_reported_as_31_2():
    hw = {
        "gpus": ["NVIDIA GeForce RTX 4060 Laptop GPU, 8188 MiB"],
        "vram_gb": 8.0,
        "ram_gb": 31.2,
    }
    result = check_qwen4_hardware(hardware=hw)
    assert result["ok"] is True
    assert result["problems"] == []


def test_hardware_check_rejects_low_ram_and_vram():
    hw = {
        "gpus": ["NVIDIA GeForce GTX 1660, 6144 MiB"],
        "vram_gb": 6.0,
        "ram_gb": 16.0,
    }
    result = check_qwen4_hardware(hardware=hw)
    assert result["ok"] is False
    text = "\n".join(result["problems"])
    assert "显存不足" in text
    assert "内存不足" in text


def test_hardware_check_rejects_no_nvidia_gpu():
    hw = {"gpus": [], "vram_gb": 0.0, "ram_gb": 32.0}
    result = check_qwen4_hardware(hardware=hw)
    assert result["ok"] is False
    assert "未检测到 NVIDIA 显卡" in result["problems"][0]


def test_choose_install_dir_prefers_base_drive_when_enough(tmp_path):
    free = SimpleNamespace(free=200 * 1024 ** 3)
    choice = choose_qwen4_install_dir(
        tmp_path, disk_usage=lambda _path: free, drives=[]
    )
    assert choice["ok"] is True
    assert choice["fallback"] is False
    assert choice["path"] == tmp_path / "data" / "qwen4"


def test_choose_install_dir_falls_back_to_other_drive(tmp_path):
    def usage(path):
        anchor = str(Path(path).anchor).upper()
        if anchor.startswith("C:"):
            return SimpleNamespace(free=10 * 1024 ** 3)
        if anchor.startswith("D:"):
            return SimpleNamespace(free=20 * 1024 ** 3)
        return SimpleNamespace(free=100 * 1024 ** 3)

    choice = choose_qwen4_install_dir(
        tmp_path,
        required_bytes=56 * 1024 ** 3,
        disk_usage=usage,
        drives=["C:\\", "D:\\", "E:\\"],
    )
    assert choice["ok"] is True
    assert choice["fallback"] is True
    assert choice["path"] == Path("E:\\") / "BiliLiveAutoTL-Qwen4"


def test_choose_install_dir_reports_when_no_drive_enough(tmp_path):
    def usage(path):
        anchor = str(Path(path).anchor).upper()
        if anchor.startswith("C:"):
            return SimpleNamespace(free=10 * 1024 ** 3)
        return SimpleNamespace(free=20 * 1024 ** 3)

    choice = choose_qwen4_install_dir(
        tmp_path,
        required_bytes=56 * 1024 ** 3,
        disk_usage=usage,
        drives=["C:\\", "D:\\", "E:\\"],
    )
    assert choice["ok"] is False


def test_configure_creates_strata_config_and_active_scheme(tmp_path):
    prepare_base(tmp_path)
    install_dir = tmp_path / "data" / "qwen4"
    scheme = configure_qwen4(tmp_path, install_dir)
    assert scheme["id"] == QWEN4_SCHEME_ID
    assert scheme["name"] == QWEN4_SCHEME_NAME
    assert scheme["api_base"] == QWEN4_API_BASE
    assert scheme["model"] == QWEN4_MODEL_ID
    assert scheme["thinking_style"] == "off"

    cfg = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    strata = cfg["strata"]
    assert strata["enabled"] is True
    assert strata["install_dir"] == str(install_dir.resolve())
    assert strata["port"] == 18080
    assert Path(strata["profile"]).name == "strata-qwen4.json"
    assert Path(strata["python"]).is_file() is False  # 这里只验证路径结构
    assert strata["env"]["STRATA_DATA_DIR"].endswith("data")

    store = load_scheme_store(tmp_path)
    assert store["active"] == QWEN4_SCHEME_ID
    assert any(item["id"] == QWEN4_SCHEME_ID for item in store["schemes"])
    ini = (tmp_path / "用户设置.ini").read_text(encoding="utf-8")
    assert f"翻译方案 = {QWEN4_SCHEME_NAME}" in ini

    from src.secret_store import read_scheme_key

    assert read_scheme_key(tmp_path, QWEN4_SCHEME_ID) == "local"


def test_configure_migrates_old_qwen_scheme_id(tmp_path):
    prepare_base(tmp_path)
    store = ensure_scheme_store(tmp_path)
    old = normalize_scheme(
        {
            "id": "qwen4-local-test",
            "name": "Qwen4-35B-A3B（本机测试）",
            "type": "openai",
            "api_base": QWEN4_API_BASE,
            "model": QWEN4_MODEL_ID,
            "thinking_style": "off",
        }
    )
    save_scheme_store(
        tmp_path,
        {
            "version": 2,
            "active": "qwen4-local-test",
            "schemes": list(store["schemes"]) + [old],
        },
    )
    configure_qwen4(tmp_path, tmp_path / "data" / "qwen4")
    loaded = load_scheme_store(tmp_path)
    ids = [item["id"] for item in loaded["schemes"]]
    assert "qwen4-local-test" not in ids
    assert QWEN4_SCHEME_ID in ids
    assert loaded["active"] == QWEN4_SCHEME_ID


def test_status_and_installed_detection(tmp_path, monkeypatch):
    prepare_base(tmp_path)
    root = tmp_path / "data" / "qwen4"
    install_dir = root
    monkeypatch.setattr(
        qwen_setup,
        "MODEL_SHARDS",
        (
            (qwen_setup.MODEL_SHARDS[0][0], 1),
            (qwen_setup.MODEL_SHARDS[1][0], 1),
        ),
    )
    monkeypatch.setattr(qwen_setup, "TRUNK_SIZE", 5)
    monkeypatch.setattr(qwen_setup, "PACK_DENSE_SIZE", 5)
    _fake_qwen_install_files(install_dir)
    assert qwen4_installed(install_dir) is True

    configure_qwen4(tmp_path, install_dir)
    status = qwen4_status(tmp_path)
    assert status["installed"] is True
    assert status["configured"] is True
    assert status["scheme_active"] is True
    assert status["scheme"]["id"] == QWEN4_SCHEME_ID


def test_remove_qwen4_deletes_files_scheme_and_config(tmp_path):
    prepare_base(tmp_path)
    install_dir = tmp_path / "data" / "qwen4"
    _fake_qwen_install_files(install_dir)
    (install_dir / "qwen4-install.json").write_text("{}", encoding="utf-8")
    configure_qwen4(tmp_path, install_dir)

    result = remove_qwen4(tmp_path)
    assert result["deleted"] is True
    assert result["bytes_freed"] > 0
    assert result["removed_schemes"] == [QWEN4_SCHEME_ID]
    assert not install_dir.exists()
    cfg = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    assert "strata" not in cfg
    store = load_scheme_store(tmp_path)
    assert all(item["id"] != QWEN4_SCHEME_ID for item in store["schemes"])
    assert store["active"] != QWEN4_SCHEME_ID
    ini = (tmp_path / "用户设置.ini").read_text(encoding="utf-8")
    assert QWEN4_SCHEME_NAME not in ini


def test_remove_qwen4_does_not_delete_unrelated_directory(tmp_path):
    prepare_base(tmp_path)
    other = tmp_path / "important"
    other.mkdir()
    (other / "keep.txt").write_text("keep", encoding="utf-8")
    configure_qwen4(tmp_path, other)
    result = remove_qwen4(tmp_path)
    assert result["deleted"] is False
    assert (other / "keep.txt").is_file()


def test_write_profile_contains_expected_engine_args(tmp_path):
    layout = qwen_setup.qwen4_layout(tmp_path / "q")
    write_qwen4_profile(layout)
    data = json.loads(layout["profile_json"].read_text(encoding="utf-8"))
    assert data["port"] == 18080
    assert data["host"] == "127.0.0.1"
    args = data["args"]
    assert args[args.index("--vram-reserve-mib") + 1] == "1536"
    assert "--ple-gguf" in args
    assert data["tokenizer"].endswith("tokenizer")


def test_install_qwen4_end_to_end_with_fakes(tmp_path, monkeypatch):
    prepare_base(tmp_path)
    monkeypatch.setattr(
        qwen_setup,
        "MODEL_SHARDS",
        (
            (qwen_setup.MODEL_SHARDS[0][0], 4),
            (qwen_setup.MODEL_SHARDS[1][0], 3),
        ),
    )
    monkeypatch.setattr(qwen_setup, "TRUNK_SIZE", 5)
    monkeypatch.setattr(qwen_setup, "PACK_DENSE_SIZE", 5)
    monkeypatch.setattr(qwen_setup, "CONTROL_ZIP_SIZE", 11)
    monkeypatch.setattr(qwen_setup, "ENGINE_TAR_SIZE", 13)
    monkeypatch.setattr(
        qwen_setup, "_free_bytes", lambda *_a, **_k: 200 * 1024 ** 3
    )
    install_dir = tmp_path / "data" / "qwen4"
    logs = []

    def fake_downloader(url, dest, **kwargs):
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        expected = kwargs.get("expected_size") or 1
        dest.write_bytes(b"x" * expected)
        return dest

    def fake_zip(archive, target):
        target.mkdir(parents=True, exist_ok=True)
        (target / "python").mkdir(exist_ok=True)
        (target / "python" / "python.exe").write_bytes(b"py")
        (target / "strata.py").write_bytes(b"script")

    def fake_tar(archive, target):
        target.mkdir(parents=True, exist_ok=True)
        (target / "strata.exe").write_bytes(b"exe")

    def fake_runner(cmd, **kwargs):
        joined = " ".join(str(item) for item in cmd)
        layout = qwen_setup.qwen4_layout(install_dir)
        if "qwen4_split_gguf.py" in joined:
            layout["trunk"].write_bytes(b"trunk")
        elif "iq_pack.py" in joined:
            layout["pack_dense"].parent.mkdir(parents=True, exist_ok=True)
            layout["pack_dense"].write_bytes(b"dense")
            (layout["tokenizer"]).mkdir(parents=True, exist_ok=True)
            (layout["tokenizer"] / "tokenizer.json").write_text(
                "{}", encoding="utf-8"
            )
        elif "write_uniform_profile" in joined:
            layout["expert_profile"].parent.mkdir(parents=True, exist_ok=True)
            layout["expert_profile"].write_bytes(b"profile")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(qwen_setup, "_extract_zip", fake_zip)
    monkeypatch.setattr(qwen_setup, "_extract_tar", fake_tar)
    result = install_qwen4(
        tmp_path,
        install_dir,
        log=logs.append,
        downloader=fake_downloader,
        runner=fake_runner,
        check_hardware=False,
    )
    assert result["install_dir"] == str(install_dir.resolve())
    assert qwen4_installed(install_dir) is True
    assert any("完成" in line for line in logs)
    cfg = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    assert cfg["strata"]["enabled"] is True
    store = load_scheme_store(tmp_path)
    assert store["active"] == QWEN4_SCHEME_ID


def test_choose_install_dir_keeps_partial_download_on_base_drive(
    tmp_path, monkeypatch
):
    partial = tmp_path / "data" / "qwen4"
    partial.mkdir(parents=True)
    (partial / "partial.bin").write_bytes(b"x")
    monkeypatch.setattr(
        qwen_setup, "estimated_missing_bytes", lambda _path: 20 * 1024 ** 3
    )
    choice = choose_qwen4_install_dir(
        tmp_path,
        required_bytes=56 * 1024 ** 3,
        disk_usage=lambda _path: SimpleNamespace(free=30 * 1024 ** 3),
        drives=["D:\\"],
    )
    assert choice["ok"] is True
    assert choice["fallback"] is False
    assert choice["path"] == partial
