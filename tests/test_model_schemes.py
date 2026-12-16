# -*- coding: utf-8 -*-
import json
import shutil
from pathlib import Path

import pytest

from src.model_schemes import (
    LOCAL_API_BASE,
    SchemeError,
    add_local_scheme,
    build_legacy_store,
    ensure_scheme_store,
    load_scheme_store,
    new_scheme_id,
    normalize_scheme,
    save_scheme_store,
    schemes_path,
    validate_scheme,
)
from src.secret_store import read_scheme_key, scheme_key_path, write_scheme_key

ROOT = Path(__file__).resolve().parents[1]


def openai_scheme(**overrides):
    raw = {
        "id": "my-scheme",
        "name": "我的方案",
        "type": "openai",
        "api_base": "https://example.com/v1",
        "model": "my-model",
        "proxy": "",
        "temperature": 0.3,
        "context_turns": 5,
        "thinking_style": "off",
        "timeout_seconds": 30,
    }
    raw.update(overrides)
    return raw


def legacy_ini():
    return {
        "翻译": {
            "翻译模型": "custom",
            "模型": "deepseek-chat",
            "Gemini模型": "gemini-3.5-flash",
            "DeepSeek地址": "https://api.deepseek.com",
            "Gemini地址": "https://gemini.example/v1/",
            "Gemini代理": "http://127.0.0.1:7897",
            "自定义模型": "silicon-model",
            "自定义地址": "https://api.siliconflow.cn/v1",
            "自定义代理": "",
            "自定义温度": "0.2",
            "上下文轮数": "8",
            "本地上下文轮数": "2",
            "温度": "0.1",
        }
    }


def legacy_config(**overrides):
    translation = {
        "api_key": "sk-plaintext-deepseek",
        "model": "deepseek-flash",
        "api_base": "https://api.deepseek.com",
        "timeout_seconds": 15,
        "context_turns": 3,
        "temperature": 0.3,
        "local_context_turns": 3,
        "local_temperature": 0.3,
        "gemini_model": "gemini-3.5-flash",
        "gemini_api_base": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "gemini_proxy": "http://127.0.0.1:7897",
        "custom_model": "gpt-4o-mini",
        "custom_api_base": "https://api.openai.com/v1",
        "custom_proxy": "",
        "custom_temperature": 0.3,
        "custom_thinking_style": "off",
        "thinking_style": "deepseek",
    }
    translation.update(overrides)
    return {"translation": translation}


def test_scheme_store_roundtrip(tmp_path):
    scheme = normalize_scheme(openai_scheme())
    save_scheme_store(
        tmp_path,
        {"version": 1, "active": scheme["id"], "schemes": [scheme]},
    )
    loaded = load_scheme_store(tmp_path)
    assert loaded is not None
    assert loaded["active"] == "my-scheme"
    assert loaded["schemes"][0]["name"] == "我的方案"
    assert loaded["schemes"][0]["context_turns"] == 5
    assert schemes_path(tmp_path).exists()


def test_missing_store_returns_none(tmp_path):
    assert load_scheme_store(tmp_path) is None


def test_scheme_key_is_encrypted(tmp_path):
    write_scheme_key(tmp_path, "my-scheme", "sk-scheme-secret")
    assert read_scheme_key(tmp_path, "my-scheme") == "sk-scheme-secret"
    assert b"sk-scheme-secret" not in scheme_key_path(
        tmp_path, "my-scheme"
    ).read_bytes()


def test_scheme_key_rejects_path_traversal(tmp_path):
    with pytest.raises(ValueError):
        scheme_key_path(tmp_path, "../escape")


def test_local_scheme_forces_fixed_api_base_and_model():
    scheme = normalize_scheme(
        {
            "id": "local",
            "name": "本地",
            "type": "ollama",
            "api_base": "https://should-be-ignored.example",
            "model": "",
            "proxy": "http://127.0.0.1:1080",
        }
    )
    assert scheme["api_base"] == LOCAL_API_BASE
    assert scheme["model"] == "hunyuan-mt-7b:q5_k_m"
    assert scheme["proxy"] == ""
    assert scheme["thinking_style"] == "off"


@pytest.mark.parametrize(
    "overrides,message",
    [
        ({"name": ""}, "方案名称"),
        ({"type": "unknown"}, "方案类型"),
        ({"model": ""}, "模型名称"),
        ({"api_base": ""}, "API 地址"),
        ({"api_base": "ftp://example.com"}, "API 地址"),
        ({"proxy": "127.0.0.1:1080"}, "代理"),
        ({"temperature": "2.5"}, "温度"),
        ({"context_turns": "21"}, "上下文轮数"),
        ({"thinking_style": "weird"}, "思考模式"),
        ({"id": "bad/id"}, "方案 ID"),
    ],
)
def test_validate_scheme_rejects_bad_values(overrides, message):
    with pytest.raises(SchemeError) as exc:
        validate_scheme(normalize_scheme(openai_scheme(**overrides)))
    assert message in str(exc.value)


def test_validate_scheme_rejects_duplicate_names():
    one = normalize_scheme(openai_scheme(id="one", name="重复"))
    two = normalize_scheme(openai_scheme(id="two", name="重复"))
    with pytest.raises(SchemeError) as exc:
        validate_scheme(two, existing=one)
    assert "重名" in str(exc.value)


def test_validate_scheme_rejects_duplicate_ids():
    one = normalize_scheme(openai_scheme(id="same", name="一"))
    two = normalize_scheme(openai_scheme(id="same", name="二"))
    with pytest.raises(SchemeError) as exc:
        validate_scheme(two, existing=one)
    assert "ID 不能重复" in str(exc.value)


def test_load_store_rejects_duplicate_names(tmp_path):
    one = normalize_scheme(openai_scheme(id="one", name="重复"))
    two = normalize_scheme(openai_scheme(id="two", name="重复"))
    path = schemes_path(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {"version": 1, "active": "one", "schemes": [one, two]},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    with pytest.raises(SchemeError) as exc:
        load_scheme_store(tmp_path)
    assert "重名" in str(exc.value)


def test_new_scheme_id_is_safe():
    scheme_id = new_scheme_id()
    assert scheme_id
    assert "/" not in scheme_id
    assert "\\" not in scheme_id


def test_build_legacy_store_keeps_all_four_profiles(tmp_path, monkeypatch):
    write_scheme_key(tmp_path, "gemini", "gemini-encrypted")
    # build_legacy_store reads the old encrypted Gemini/custom key files.
    monkeypatch.setattr(
        "src.model_schemes.read_gemini_key", lambda base: "gemini-key"
    )
    monkeypatch.setattr(
        "src.model_schemes.read_custom_key", lambda base: "custom-key"
    )
    store, keys = build_legacy_store(
        tmp_path, legacy_ini(), legacy_config()
    )
    by_id = {scheme["id"]: scheme for scheme in store["schemes"]}
    assert set(by_id) == {"deepseek", "gemini", "custom", "hunyuan"}
    assert store["active"] == "custom"
    assert by_id["deepseek"]["model"] == "deepseek-chat"
    assert by_id["deepseek"]["context_turns"] == 8
    assert by_id["gemini"]["api_base"] == "https://gemini.example/v1/"
    assert by_id["gemini"]["proxy"] == "http://127.0.0.1:7897"
    assert by_id["custom"]["model"] == "silicon-model"
    assert by_id["custom"]["temperature"] == pytest.approx(0.2)
    assert by_id["hunyuan"]["type"] == "ollama"
    assert by_id["hunyuan"]["context_turns"] == 2
    assert by_id["hunyuan"]["temperature"] == pytest.approx(0.1)
    assert keys["deepseek"] == "sk-plaintext-deepseek"
    assert keys["gemini"] == "gemini-key"
    assert keys["custom"] == "custom-key"
    assert keys["hunyuan"] == ""


def test_openai_scheme_defaults_to_auto_thinking_and_new_flags():
    raw = openai_scheme()
    raw.pop("thinking_style")
    scheme = normalize_scheme(raw)
    assert scheme["thinking_style"] == "auto"
    assert scheme["streaming"] is True
    assert scheme["json_response"] is False
    assert scheme["no_system_role"] is False


def test_scheme_roundtrip_preserves_new_flags(tmp_path):
    scheme = normalize_scheme(
        openai_scheme(
            thinking_style="auto",
            streaming=False,
            json_response=True,
            no_system_role=True,
        )
    )
    save_scheme_store(
        tmp_path,
        {"version": 1, "active": scheme["id"], "schemes": [scheme]},
    )
    loaded = load_scheme_store(tmp_path)
    saved = loaded["schemes"][0]
    assert loaded["version"] == 2
    assert saved["thinking_style"] == "auto"
    assert saved["streaming"] is False
    assert saved["json_response"] is True
    assert saved["no_system_role"] is True
    data = json.loads(
        schemes_path(tmp_path).read_text(encoding="utf-8")
    )
    assert data["version"] == 2


def test_old_store_migrates_openai_off_thinking_to_auto(tmp_path):
    path = schemes_path(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "active": "remote",
                "schemes": [
                    openai_scheme(
                        id="remote",
                        name="云端",
                        thinking_style="off",
                    ),
                    openai_scheme(
                        id="local",
                        name="本地",
                        type="ollama",
                        thinking_style="off",
                    ),
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    loaded = load_scheme_store(tmp_path)
    by_id = {item["id"]: item for item in loaded["schemes"]}
    assert loaded["version"] == 2
    assert by_id["remote"]["thinking_style"] == "auto"
    assert by_id["local"]["thinking_style"] == "off"


def test_ensure_scheme_store_persists_v1_migration(tmp_path):
    path = schemes_path(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "active": "remote",
                "schemes": [
                    openai_scheme(
                        id="remote",
                        name="云端",
                        thinking_style="off",
                    )
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    store = ensure_scheme_store(tmp_path)
    assert store["schemes"][0]["thinking_style"] == "auto"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["version"] == 2
    assert data["schemes"][0]["thinking_style"] == "auto"


def test_validate_scheme_accepts_auto_thinking():
    scheme = normalize_scheme(openai_scheme(thinking_style="auto"))
    validate_scheme(scheme)


def test_normalize_rejects_non_bool_flag():
    with pytest.raises(SchemeError) as exc:
        normalize_scheme(openai_scheme(streaming="maybe"))
    assert "流式传输" in str(exc.value)


def test_ensure_scheme_store_writes_keys_and_clears_plaintext(tmp_path):
    (tmp_path / "config.json").write_text(
        json.dumps(legacy_config(), ensure_ascii=False), encoding="utf-8"
    )
    (tmp_path / "用户设置.ini").write_text(
        "[翻译]\n翻译模型 = custom\n自定义模型 = silicon-model\n"
        "自定义地址 = https://api.siliconflow.cn/v1\n"
        "自定义温度 = 0.2\n上下文轮数 = 8\n",
        encoding="utf-8",
    )
    store = ensure_scheme_store(tmp_path)
    assert store["active"] == "custom"
    assert read_scheme_key(tmp_path, "deepseek") == "sk-plaintext-deepseek"
    config = json.loads(
        (tmp_path / "config.json").read_text(encoding="utf-8")
    )
    assert config["translation"]["api_key"] == ""
    assert load_scheme_store(tmp_path) is not None


def test_add_local_scheme_creates_once_and_keeps_active(tmp_path):
    shutil.copy(ROOT / "models.json", tmp_path / "models.json")
    store = ensure_scheme_store(
        tmp_path, ini=legacy_ini(), config=legacy_config()
    )
    active_before = store["active"]

    scheme, added = add_local_scheme(tmp_path, "qwen3:8b")

    assert added is True
    assert scheme["name"] == "本地 Qwen3 8B"
    assert scheme["type"] == "ollama"
    assert scheme["model"] == "qwen3:8b"
    assert scheme["api_base"] == LOCAL_API_BASE
    assert scheme["proxy"] == ""
    assert scheme["thinking_style"] == "off"
    loaded = load_scheme_store(tmp_path)
    assert loaded["active"] == active_before
    assert {
        "id": scheme["id"],
        "name": "本地 Qwen3 8B",
        "type": "ollama",
        "model": "qwen3:8b",
        "api_base": LOCAL_API_BASE,
    }.items() <= next(
        item for item in loaded["schemes"] if item["id"] == scheme["id"]
    ).items()

    again, added_again = add_local_scheme(tmp_path, "qwen3:8b")
    assert added_again is False
    assert again["id"] == scheme["id"]
    assert len(load_scheme_store(tmp_path)["schemes"]) == len(
        loaded["schemes"]
    )


def test_add_local_scheme_reuses_default_hunyuan(tmp_path):
    ensure_scheme_store(tmp_path, ini=legacy_ini(), config=legacy_config())
    before = load_scheme_store(tmp_path)

    scheme, added = add_local_scheme(tmp_path, "hunyuan-mt-7b:q5_k_m")

    assert added is False
    assert scheme["name"] == "本地 Hunyuan"
    assert len(load_scheme_store(tmp_path)["schemes"]) == len(
        before["schemes"]
    )


def test_add_local_scheme_avoids_duplicate_name(tmp_path):
    shutil.copy(ROOT / "models.json", tmp_path / "models.json")
    scheme = normalize_scheme(
        {
            "id": "existing-local",
            "name": "本地 Qwen3 8B",
            "type": "ollama",
            "model": "some-other-model",
        }
    )
    save_scheme_store(
        tmp_path,
        {"version": 2, "active": "existing-local", "schemes": [scheme]},
    )

    created, added = add_local_scheme(tmp_path, "qwen3:8b")

    assert added is True
    assert created["name"] == "本地 Qwen3 8B (2)"
    assert created["model"] == "qwen3:8b"
