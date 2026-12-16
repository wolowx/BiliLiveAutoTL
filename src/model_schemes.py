# -*- coding: utf-8 -*-
"""翻译方案：任意 OpenAI 兼容服务 + 本地 Ollama。

方案本身（名称、地址、模型、代理、温度、上下文）存
``data/翻译方案.json``；API Key 用 DPAPI 加密存
``data/keys/<方案id>.bin``，不落明文。
"""

from __future__ import annotations

import json
import logging
import math
import re
import uuid
from pathlib import Path

from src.secret_store import (
    read_custom_key,
    read_gemini_key,
    read_scheme_key,
    write_scheme_key,
)
from src.settings_store import read_ini, write_api_key

log = logging.getLogger(__name__)

SCHEMES_RELATIVE = Path("data") / "翻译方案.json"
SCHEME_STORE_VERSION = 2
LOCAL_API_BASE = "http://127.0.0.1:11434/v1"
DEFAULT_LOCAL_MODEL = "hunyuan-mt-7b:q5_k_m"
SCHEME_TYPES = ("openai", "ollama")
THINKING_STYLES = ("auto", "off", "deepseek", "qwen", "vllm", "openai")
_SCHEME_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_DEFAULT_OPENAI_BASE = "https://api.deepseek.com"


class SchemeError(Exception):
    """方案读写/校验错误；message 可直接展示给用户。"""


def schemes_path(base_dir: Path) -> Path:
    return Path(base_dir) / SCHEMES_RELATIVE


def new_scheme_id() -> str:
    return "scheme-" + uuid.uuid4().hex[:12]


def _text(value, default: str = "") -> str:
    if value is None:
        return default
    text = str(value).strip()
    return text if text else default


def _number(value, default: float, label: str) -> float:
    if value is None or str(value).strip() == "":
        return float(default)
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise SchemeError(f"{label} 必须填数字") from exc
    if not math.isfinite(number):
        raise SchemeError(f"{label} 必须填数字")
    return number


def _integer(value, default: int, label: str) -> int:
    number = _number(value, default, label)
    if not number.is_integer():
        raise SchemeError(f"{label} 必须填整数")
    return int(number)


_TRUE_TEXT = {"1", "true", "yes", "on", "是", "开"}
_FALSE_TEXT = {"0", "false", "no", "off", "否", "关"}


def _flag(value, default: bool, label: str) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if not text:
        return default
    if text in _TRUE_TEXT:
        return True
    if text in _FALSE_TEXT:
        return False
    raise SchemeError(f"{label} 必须是是/否")


def normalize_scheme(raw: dict) -> dict:
    """补齐默认值并转换成内部类型；范围/名称由 validate_scheme 检查。"""
    if not isinstance(raw, dict):
        raise SchemeError("方案必须是对象")
    kind = _text(raw.get("type"), "openai").lower()
    if kind not in SCHEME_TYPES:
        kind = _text(raw.get("type"), "openai")
    if kind == "ollama":
        api_base = LOCAL_API_BASE
        model = _text(raw.get("model"), DEFAULT_LOCAL_MODEL)
        proxy = ""
        thinking_style = "off"
        timeout_default = 20.0
    else:
        api_base = _text(raw.get("api_base"), "")
        model = _text(raw.get("model"), "")
        proxy = _text(raw.get("proxy"), "")
        thinking_style = _text(raw.get("thinking_style"), "auto").lower()
        timeout_default = 30.0
    return {
        "id": _text(raw.get("id"), new_scheme_id()),
        "name": _text(raw.get("name"), ""),
        "type": kind,
        "api_base": api_base,
        "model": model,
        "proxy": proxy,
        "temperature": _number(raw.get("temperature"), 0.3, "温度"),
        "context_turns": _integer(raw.get("context_turns"), 3, "上下文轮数"),
        "thinking_style": thinking_style,
        "streaming": _flag(raw.get("streaming"), True, "流式传输"),
        "json_response": _flag(raw.get("json_response"), False, "JSON 响应"),
        "no_system_role": _flag(
            raw.get("no_system_role"), False, "无 system 角色"
        ),
        "timeout_seconds": _number(
            raw.get("timeout_seconds"), timeout_default, "超时时间"
        ),
    }


def _existing_list(existing) -> list[dict]:
    if existing is None:
        return []
    if isinstance(existing, dict):
        return [existing]
    return [item for item in existing if isinstance(item, dict)]


def validate_scheme(scheme: dict, existing=None) -> None:
    """校验一个已 normalize 的方案；existing 用于检查重名。"""
    if not isinstance(scheme, dict):
        raise SchemeError("方案必须是对象")
    scheme_id = _text(scheme.get("id"))
    if not _SCHEME_ID_RE.fullmatch(scheme_id):
        raise SchemeError("方案 ID 只能包含字母、数字、下划线或短横线")
    name = _text(scheme.get("name"))
    if not name:
        raise SchemeError("方案名称不能为空")
    if len(name) > 60:
        raise SchemeError("方案名称不能超过 60 个字")
    for other in _existing_list(existing):
        if _text(other.get("id")) == scheme_id:
            raise SchemeError(f"方案 ID 不能重复：{scheme_id}")
        if _text(other.get("name")) == name:
            raise SchemeError(f"方案名称不能重名：{name}")

    kind = _text(scheme.get("type")).lower()
    if kind not in SCHEME_TYPES:
        raise SchemeError("方案类型必须是 OpenAI 兼容或本地 Ollama")
    model = _text(scheme.get("model"))
    if not model:
        raise SchemeError("模型名称不能为空")
    api_base = _text(scheme.get("api_base"))
    if not api_base.startswith(("http://", "https://")):
        raise SchemeError("API 地址必须以 http:// 或 https:// 开头")
    proxy = _text(scheme.get("proxy"))
    if proxy and not proxy.startswith(("http://", "https://")):
        raise SchemeError("代理必须以 http:// 或 https:// 开头（留空 = 直连）")
    if kind == "ollama" and proxy:
        raise SchemeError("本地 Ollama 方案不使用代理")
    try:
        temperature = float(scheme.get("temperature", 0.3))
    except (TypeError, ValueError) as exc:
        raise SchemeError("温度必须填数字") from exc
    if not 0 <= temperature <= 2:
        raise SchemeError("温度必须在 0~2 之间")
    context = scheme.get("context_turns", 3)
    if isinstance(context, bool) or not isinstance(context, int):
        raise SchemeError("上下文轮数必须填整数")
    if not 0 <= context <= 20:
        raise SchemeError("上下文轮数必须在 0~20 之间")
    thinking = _text(scheme.get("thinking_style"), "auto").lower()
    if thinking not in THINKING_STYLES:
        raise SchemeError(
            "思考模式只能是 auto、off、deepseek、qwen、vllm 或 openai"
        )
    try:
        timeout = float(scheme.get("timeout_seconds", 30))
    except (TypeError, ValueError) as exc:
        raise SchemeError("超时时间必须填数字") from exc
    if not 5 <= timeout <= 300:
        raise SchemeError("超时时间必须在 5~300 秒之间")


def _read_json(path: Path) -> dict:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SchemeError(f"{path.name} 不是 UTF-8 编码") from exc
    except OSError as exc:
        raise SchemeError(f"无法读取 {path.name}: {exc}") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SchemeError(f"{path.name} 不是合法 JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise SchemeError(f"{path.name} 顶层必须是对象")
    return data


def load_scheme_store(base_dir: Path) -> dict | None:
    path = schemes_path(base_dir)
    if not path.exists():
        return None
    data = _read_json(path)
    try:
        store_version = int(data.get("version") or 1)
    except (TypeError, ValueError):
        store_version = 1
    raw_schemes = data.get("schemes")
    if not isinstance(raw_schemes, list) or not raw_schemes:
        raise SchemeError(f"{path.name} 里没有任何翻译方案")
    schemes: list[dict] = []
    for raw in raw_schemes:
        scheme = normalize_scheme(raw)
        # v1 的 openai 方案默认 off（“不发送”），思考其实没被禁用；
        # 升级时把沿用旧默认值的云端方案改成 auto。本地 Ollama 保持不变。
        if (
            store_version < 2
            and scheme["type"] == "openai"
            and scheme["thinking_style"] == "off"
        ):
            scheme["thinking_style"] = "auto"
        validate_scheme(scheme, existing=schemes)
        schemes.append(scheme)
    ids = {scheme["id"] for scheme in schemes}
    active = _text(data.get("active"))
    if active not in ids:
        if active:
            log.warning("翻译方案：active=%s 不存在，改用第一个方案", active)
        active = schemes[0]["id"]
    return {
        "version": SCHEME_STORE_VERSION,
        "active": active,
        "schemes": schemes,
    }


def save_scheme_store(base_dir: Path, store: dict) -> None:
    schemes = store.get("schemes")
    if not isinstance(schemes, list) or not schemes:
        raise SchemeError("至少需要一个翻译方案")
    normalized: list[dict] = []
    for raw in schemes:
        scheme = normalize_scheme(raw)
        validate_scheme(scheme, existing=normalized)
        normalized.append(scheme)
    active = _text(store.get("active"))
    if active not in {scheme["id"] for scheme in normalized}:
        active = normalized[0]["id"]
    path = schemes_path(base_dir)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(
                {
                    "version": SCHEME_STORE_VERSION,
                    "active": active,
                    "schemes": normalized,
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        tmp.replace(path)
    except OSError as exc:
        raise SchemeError(f"无法写入 {path.name}: {exc}") from exc


def read_config_json(path: Path) -> dict:
    if not path.exists():
        return {}
    return _read_json(path)


def _safe_text(value, default: str) -> str:
    return _text(value, default)


def _safe_float(value, default: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _safe_int(value, default: int) -> int:
    number = _safe_float(value, default)
    return int(number) if number.is_integer() else default


def _legacy_active(ini: dict, config: dict) -> str:
    raw = _safe_text(
        (ini.get("翻译") or {}).get("翻译模型"),
        _safe_text(
            (config.get("translation") or {}).get("model_profile"),
            "deepseek",
        ),
    ).lower()
    aliases = {
        "": "deepseek",
        "deepseek": "deepseek",
        "云端": "deepseek",
        "deepseek-flash": "deepseek",
        "gemini": "gemini",
        "google": "gemini",
        "谷歌": "gemini",
        "custom": "custom",
        "openai": "custom",
        "自定义": "custom",
        "hunyuan": "hunyuan",
        "local": "hunyuan",
        "本地": "hunyuan",
        "hunyuan-mt-7b": "hunyuan",
    }
    return aliases.get(raw, "deepseek")


def build_legacy_store(
    base_dir: Path, ini: dict, config: dict
) -> tuple[dict, dict[str, str]]:
    """把旧的四个固定档迁移成方案；返回 (store, 方案id->Key)。"""
    ini = ini or {}
    config = config or {}
    tr_ini = ini.get("翻译") or {}
    tr_cfg = config.get("translation") or {}

    def ini_value(key: str, cfg_key: str, default):
        if key in tr_ini:
            return tr_ini[key]
        return tr_cfg.get(cfg_key, default)

    context = _safe_int(
        ini_value("上下文轮数", "context_turns", 3), 3
    )
    custom_temperature = _safe_float(
        ini_value("自定义温度", "custom_temperature", 0.3), 0.3
    )
    local_context = _safe_int(
        ini_value("本地上下文轮数", "local_context_turns", 3), 3
    )
    local_temperature = _safe_float(
        ini_value("温度", "local_temperature", 0.3), 0.3
    )
    deepseek_temperature = _safe_float(
        tr_cfg.get("temperature", 0.3), 0.3
    )
    custom_thinking = _safe_text(
        tr_cfg.get("custom_thinking_style"), "auto"
    )
    if custom_thinking == "off":
        # 旧版默认 off 表示“不发送”，并没有真正禁用思考；迁移时改用 auto。
        custom_thinking = "auto"

    raw_schemes = [
        {
            "id": "deepseek",
            "name": "DeepSeek",
            "type": "openai",
            "api_base": _safe_text(
                ini_value("DeepSeek地址", "api_base", _DEFAULT_OPENAI_BASE),
                _DEFAULT_OPENAI_BASE,
            ),
            "model": _safe_text(
                ini_value("模型", "model", "deepseek-flash"),
                "deepseek-flash",
            ),
            "proxy": "",
            "temperature": deepseek_temperature,
            "context_turns": context,
            "thinking_style": _safe_text(
                tr_cfg.get("thinking_style"), "deepseek"
            ),
            "timeout_seconds": _safe_float(
                tr_cfg.get("timeout_seconds"), 15.0
            ),
        },
        {
            "id": "gemini",
            "name": "Gemini",
            "type": "openai",
            "api_base": _safe_text(
                ini_value(
                    "Gemini地址",
                    "gemini_api_base",
                    "https://generativelanguage.googleapis.com/v1beta/openai/",
                ),
                "https://generativelanguage.googleapis.com/v1beta/openai/",
            ),
            "model": _safe_text(
                ini_value("Gemini模型", "gemini_model", "gemini-3.5-flash"),
                "gemini-3.5-flash",
            ),
            "proxy": _safe_text(
                ini_value("Gemini代理", "gemini_proxy", ""), ""
            ),
            "temperature": deepseek_temperature,
            "context_turns": context,
            "thinking_style": "openai",
            "timeout_seconds": max(
                30.0, _safe_float(tr_cfg.get("timeout_seconds"), 30.0)
            ),
        },
        {
            "id": "custom",
            "name": "自定义（OpenAI 兼容）",
            "type": "openai",
            "api_base": _safe_text(
                ini_value(
                    "自定义地址", "custom_api_base", "https://api.openai.com/v1"
                ),
                "https://api.openai.com/v1",
            ),
            "model": _safe_text(
                ini_value("自定义模型", "custom_model", "gpt-4o-mini"),
                "gpt-4o-mini",
            ),
            "proxy": _safe_text(
                ini_value("自定义代理", "custom_proxy", ""), ""
            ),
            "temperature": custom_temperature,
            "context_turns": context,
            "thinking_style": custom_thinking,
            "timeout_seconds": max(
                30.0, _safe_float(tr_cfg.get("timeout_seconds"), 30.0)
            ),
        },
        {
            "id": "hunyuan",
            "name": "本地 Hunyuan",
            "type": "ollama",
            "api_base": LOCAL_API_BASE,
            "model": DEFAULT_LOCAL_MODEL,
            "proxy": "",
            "temperature": local_temperature,
            "context_turns": local_context,
            "thinking_style": "off",
            "timeout_seconds": max(
                20.0, _safe_float(tr_cfg.get("timeout_seconds"), 20.0)
            ),
        },
    ]
    schemes: list[dict] = []
    for raw in raw_schemes:
        try:
            scheme = normalize_scheme(raw)
            validate_scheme(scheme, existing=schemes)
        except SchemeError as exc:
            log.warning("旧配置迁移跳过方案 %s：%s", raw.get("name"), exc)
            continue
        schemes.append(scheme)
    if not schemes:
        schemes = [normalize_scheme({"id": "deepseek", "name": "DeepSeek"})]
    active = _legacy_active(ini, config)
    if active not in {scheme["id"] for scheme in schemes}:
        active = schemes[0]["id"]
    keys = {
        "deepseek": _safe_text(tr_cfg.get("api_key"), ""),
        "gemini": read_gemini_key(base_dir),
        "custom": read_custom_key(base_dir),
        "hunyuan": "",
    }
    return {
        "version": SCHEME_STORE_VERSION,
        "active": active,
        "schemes": schemes,
    }, keys


def ensure_scheme_store(
    base_dir: Path, ini: dict | None = None, config: dict | None = None
) -> dict:
    """读取方案文件；不存在时从旧配置迁移并写入（Key 加密）。"""
    path = schemes_path(base_dir)
    source_version = 1
    if path.exists():
        try:
            source_version = int(_read_json(path).get("version") or 1)
        except (SchemeError, TypeError, ValueError):
            source_version = 1
    existing = load_scheme_store(base_dir)
    if existing is not None:
        if source_version < SCHEME_STORE_VERSION:
            # 把 v1 的 off→auto 迁移写回文件，避免每次打开都重新推断。
            save_scheme_store(base_dir, existing)
        return existing
    base_dir = Path(base_dir)
    if ini is None:
        ini_path = base_dir / "用户设置.ini"
        ini = read_ini(ini_path) if ini_path.exists() else {}
    if config is None:
        config_path = base_dir / "config.json"
        if not config_path.exists():
            config_path = base_dir / "config.example.json"
        config = read_config_json(config_path)
    store, keys = build_legacy_store(base_dir, ini, config)
    for scheme in store["schemes"]:
        write_scheme_key(base_dir, scheme["id"], keys.get(scheme["id"], ""))
    save_scheme_store(base_dir, store)
    config_path = base_dir / "config.json"
    if config_path.exists():
        try:
            cfg = read_config_json(config_path)
            if (cfg.get("translation") or {}).get("api_key"):
                write_api_key(config_path, "")
        except Exception as exc:  # 迁移失败不应阻止打开设置窗口
            log.warning("清除 config.json 明文 API Key 失败：%s", exc)
    return store


def _local_model_label(base_dir: Path, model_id: str) -> str:
    """从 models.json 取模型显示名；找不到就用模型 ID。"""
    path = Path(base_dir) / "models.json"
    try:
        data = _read_json(path)
    except SchemeError:
        return model_id
    models = data.get("models") if isinstance(data, dict) else None
    if isinstance(models, list):
        for item in models:
            if not isinstance(item, dict):
                continue
            if _text(item.get("id")) == model_id:
                name = _text(item.get("name"))
                if name:
                    return name
    return model_id


def add_local_scheme(base_dir: Path, model_id: str) -> tuple[dict, bool]:
    """确保本地 Ollama 模型有一个翻译方案；返回 (方案, 是否新建)。"""
    base_dir = Path(base_dir)
    model = _text(model_id)
    if not model:
        raise SchemeError("模型名称不能为空")
    store = load_scheme_store(base_dir)
    if store is None:
        store = ensure_scheme_store(base_dir)
    schemes = [dict(item) for item in store["schemes"]]
    for item in schemes:
        if (
            _text(item.get("type")).lower() == "ollama"
            and _text(item.get("model")) == model
        ):
            return item, False
    template = next(
        (
            item
            for item in schemes
            if _text(item.get("type")).lower() == "ollama"
        ),
        {},
    )
    base_name = f"本地 {_local_model_label(base_dir, model)}"
    name = base_name[:60]
    names = {_text(item.get("name")) for item in schemes}
    if name in names:
        suffix = 2
        while True:
            tail = f" ({suffix})"
            candidate = base_name[: 60 - len(tail)] + tail
            if candidate not in names:
                name = candidate
                break
            suffix += 1
    ids = {_text(item.get("id")) for item in schemes}
    scheme_id = new_scheme_id()
    while scheme_id in ids:
        scheme_id = new_scheme_id()
    scheme = normalize_scheme(
        {
            "id": scheme_id,
            "name": name,
            "type": "ollama",
            "api_base": LOCAL_API_BASE,
            "model": model,
            "proxy": "",
            "temperature": template.get("temperature", 0.3),
            "context_turns": template.get("context_turns", 3),
            "thinking_style": "off",
            "streaming": template.get("streaming", True),
            "json_response": template.get("json_response", False),
            "no_system_role": template.get("no_system_role", False),
            "timeout_seconds": template.get("timeout_seconds", 20.0),
        }
    )
    validate_scheme(scheme, existing=schemes)
    schemes.append(scheme)
    save_scheme_store(
        base_dir,
        {
            "version": SCHEME_STORE_VERSION,
            "active": store.get("active") or scheme_id,
            "schemes": schemes,
        },
    )
    return scheme, True


def scheme_key(base_dir: Path, scheme: dict) -> str:
    if _text(scheme.get("type")).lower() == "ollama":
        return ""
    try:
        return read_scheme_key(base_dir, _text(scheme.get("id")))
    except ValueError:
        return ""
