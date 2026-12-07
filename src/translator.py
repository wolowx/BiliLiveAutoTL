# -*- coding: utf-8 -*-
"""DeepSeek / OpenAI 兼容 / 本地 Ollama 翻译。"""

from __future__ import annotations

import asyncio
import json
import logging
import re

import httpx
from openai import AsyncOpenAI

log = logging.getLogger(__name__)

TRAILING_PERIODS = "。．"
THINKING_STYLES = ("auto", "off", "deepseek", "qwen", "vllm", "openai")
JSON_INSTRUCTION = '只输出 JSON：{"t": "译文"}'

_NESTED_THINKING_MODELS = ("deepseek", "glm")
_NESTED_THINKING_ENDPOINTS = (
    "api.deepseek.com",
    "volces.com",
    "api.z.ai",
    "bigmodel.cn",
)
_QWEN_ENDPOINTS = ("siliconflow.cn", "dashscope.aliyuncs.com", "aliyuncs.com")
_PARAMLESS_ENDPOINTS = (
    "api.openai.com",
    "api.x.ai",
    "api.anthropic.com",
)


class TranslationError(Exception):
    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class TranslationAuthError(TranslationError):
    pass


class TranslationTimeout(TranslationError):
    """单次请求超时；直播场景不重试，直接丢弃这一句。"""


def strip_trailing_period(text: str) -> str:
    return text.rstrip(TRAILING_PERIODS).rstrip()


_THINK_BLOCK_RE = re.compile(r"(?is)<think\b[^>]*>.*?</think\s*>")
_THINK_TAG_RE = re.compile(r"(?i)</?think[^>]*>")


def clean_thinking(text: str) -> str:
    """清理供应商泄漏到正文里的思考标签，例如 `</think>`。

    天翼AI 等推理模型即使关闭思考，偶尔仍会把 `</think>` 和思考草稿
    混在 `delta.content` 里。优先保留最后一个 `</think>` 之后的内容
    （最终答案）；标签在末尾时保留前面的译文；标签单独出现则返回空。
    """
    if not text:
        return text
    original = text
    text = _THINK_BLOCK_RE.sub("", text)
    end = text.lower().rfind("</think")
    if end >= 0:
        close = text.find(">", end)
        if close >= 0:
            after = text[close + 1 :].strip()
            before = text[:end].strip()
            text = after or before
    text = _THINK_TAG_RE.sub("", text).strip()
    if text != original.strip():
        log.warning(
            "译文包含思考标签，已清理（%d -> %d 字）",
            len(original),
            len(text),
        )
    return text


def resolve_thinking_style(style: str, api_base: str, model: str) -> str:
    """把 auto 解析成具体供应商的禁思考方式；显式选择原样返回。"""
    value = str(style or "auto").strip().lower()
    if value in THINKING_STYLES and value != "auto":
        return value

    endpoint = str(api_base or "").lower()
    model_id = str(model or "").lower()
    if any(item in endpoint for item in _QWEN_ENDPOINTS):
        return "qwen"
    if any(item in endpoint for item in _NESTED_THINKING_ENDPOINTS):
        return "deepseek"
    if any(item in endpoint for item in _PARAMLESS_ENDPOINTS):
        return "off"
    if any(item in model_id for item in _NESTED_THINKING_MODELS):
        return "deepseek"
    return "qwen"


def thinking_disable_body(style: str) -> dict:
    if style == "deepseek":
        return {"thinking": {"type": "disabled"}}
    if style == "qwen":
        return {"enable_thinking": False}
    if style == "vllm":
        return {"chat_template_kwargs": {"enable_thinking": False}}
    if style == "openai":
        return {"reasoning_effort": "none"}
    return {}


def _as_bool(value, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on", "是", "开"):
        return True
    if text in ("0", "false", "no", "off", "否", "关"):
        return False
    return default


def _extract_json_text(content: str) -> str:
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines:
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return content
    if isinstance(data, dict):
        for key in ("t", "translation", "text", "content"):
            value = data.get(key)
            if isinstance(value, str):
                return value
    return content


class Translator:
    def __init__(self, cfg: dict, client=None):
        tcfg = (cfg or {}).get("translation", {})
        self.api_base = str(tcfg.get("api_base", "https://api.deepseek.com"))
        self.api_key = str(tcfg.get("api_key", ""))
        self.model = str(tcfg.get("model", "deepseek-flash"))
        self.scheme_id = str(tcfg.get("scheme_id") or "")
        self.timeout = float(tcfg.get("timeout_seconds", 15))
        self.context_turns = int(tcfg.get("context_turns", 3))
        self.max_tokens = int(tcfg.get("max_tokens", 512))
        self.temperature = float(tcfg.get("temperature", 0.3))
        self.system_prompt = str(tcfg.get("system_prompt", "") or "")
        self.thinking_style = resolve_thinking_style(
            str(tcfg.get("thinking_style", "auto")),
            self.api_base,
            self.model,
        )
        self.extra_body = thinking_disable_body(self.thinking_style)
        self.streaming = _as_bool(tcfg.get("streaming"), False)
        self.json_response = _as_bool(tcfg.get("json_response"), False)
        self.no_system_role = _as_bool(tcfg.get("no_system_role"), False)
        self.proxy = str(tcfg.get("proxy") or "").strip()
        log.info("翻译模型：%s（%s）", self.model, self.api_base)
        if self.thinking_style == "off":
            log.info("翻译思考参数：不发送")
        else:
            log.info(
                "翻译思考已禁用：%s 风格（%s）",
                self.thinking_style,
                self.extra_body,
            )
        if self.streaming and not self.json_response:
            log.info("翻译请求：流式")
        if self.json_response:
            log.info("翻译请求：JSON 结构化输出")
        if self.no_system_role:
            log.info("翻译请求：不使用 system 角色")
        if client is not None:
            self.client = client
        else:
            client_kwargs = {"timeout": self.timeout, "trust_env": False}
            if self.proxy:
                client_kwargs["proxy"] = self.proxy
                log.info("翻译请求使用代理：%s", self.proxy)
            self.client = AsyncOpenAI(
                api_key=self.api_key,
                base_url=self.api_base,
                http_client=httpx.AsyncClient(**client_kwargs),
            )

    def apply_hot(self, values: dict) -> None:
        """热更新翻译参数；下一次翻译请求开始使用。"""
        if not isinstance(values, dict):
            return
        temperature = values.get("temperature")
        if isinstance(temperature, (int, float)) and not isinstance(
            temperature, bool
        ):
            self.temperature = min(2.0, max(0.0, float(temperature)))
        turns = values.get("context_turns")
        if isinstance(turns, int) and not isinstance(turns, bool):
            self.context_turns = max(0, turns)
        style = values.get("thinking_style")
        if isinstance(style, str):
            self.thinking_style = resolve_thinking_style(
                style, self.api_base, self.model
            )
            self.extra_body = thinking_disable_body(self.thinking_style)
        for key, attr in (
            ("streaming", "streaming"),
            ("json_response", "json_response"),
            ("no_system_role", "no_system_role"),
        ):
            value = values.get(key)
            if isinstance(value, bool):
                setattr(self, attr, value)
        prompt = values.get("system_prompt")
        if isinstance(prompt, str):
            self.system_prompt = prompt

    def _system_content(self) -> str:
        if not self.json_response:
            return self.system_prompt
        if not self.system_prompt:
            return JSON_INSTRUCTION
        return f"{self.system_prompt}\n{JSON_INSTRUCTION}"

    def _build_messages(
        self, text: str, context: list[tuple[str, str]]
    ) -> list[dict]:
        messages: list[dict] = []
        system = self._system_content()
        turns = (
            context[-self.context_turns :]
            if self.context_turns > 0 and context
            else []
        )
        if self.no_system_role:
            for source, translation in turns:
                messages.append({"role": "user", "content": source})
                messages.append(
                    {"role": "assistant", "content": translation}
                )
            final_text = f"{system}\n\n{text}" if system else text
            messages.append({"role": "user", "content": final_text})
            return messages

        if system:
            messages.append({"role": "system", "content": system})
        for source, translation in turns:
            messages.append({"role": "user", "content": source})
            messages.append({"role": "assistant", "content": translation})
        messages.append({"role": "user", "content": text})
        return messages

    def _request_kwargs(self, text: str, context: list[tuple[str, str]]):
        stream = self.streaming and not self.json_response
        request = dict(
            model=self.model,
            messages=self._build_messages(text, context),
            max_tokens=self.max_tokens,
            temperature=self.temperature,
        )
        if self.extra_body:
            request["extra_body"] = self.extra_body
        if self.json_response:
            request["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "translation",
                    "strict": True,
                    "schema": {
                        "type": "object",
                        "properties": {"t": {"type": "string"}},
                        "required": ["t"],
                        "additionalProperties": False,
                    },
                },
            }
        if stream:
            request["stream"] = True
        return request, stream

    @staticmethod
    async def _consume_stream(response) -> str:
        parts: list[str] = []
        async for chunk in response:
            try:
                content = chunk.choices[0].delta.content
            except (AttributeError, IndexError, TypeError):
                content = None
            if content:
                parts.append(content)
        return "".join(parts)

    async def translate(self, text: str, context: list[tuple[str, str]]) -> str:
        request, stream = self._request_kwargs(text, context or [])
        try:
            response = await asyncio.wait_for(
                self.client.chat.completions.create(**request),
                timeout=self.timeout,
            )
            if stream:
                content = await asyncio.wait_for(
                    self._consume_stream(response), timeout=self.timeout
                )
            else:
                try:
                    content = response.choices[0].message.content or ""
                except (AttributeError, IndexError, TypeError):
                    content = ""
        except asyncio.TimeoutError as exc:
            raise TranslationTimeout("翻译超时") from exc
        except Exception as exc:
            status = getattr(exc, "status_code", None)
            if status is None:
                response_obj = getattr(exc, "response", None)
                status = getattr(response_obj, "status_code", None)
            name = type(exc).__name__

            if status in (401, 403) or name in (
                "AuthenticationError",
                "PermissionDeniedError",
            ):
                raise TranslationAuthError(
                    f"翻译认证失败: {status or name}"
                ) from exc
            if status == 404 or name == "NotFoundError":
                raise TranslationAuthError(
                    f"翻译模型不存在: {self.model}"
                ) from exc
            if status == 429 or name == "RateLimitError":
                retry_after = getattr(exc, "retry_after", None)
                if retry_after is None:
                    response_obj = getattr(exc, "response", None)
                    headers = getattr(response_obj, "headers", {}) or {}
                    if hasattr(headers, "get"):
                        retry_after = headers.get("retry-after")
                try:
                    retry_after = float(retry_after or 60)
                except (TypeError, ValueError):
                    retry_after = 60.0
                raise TranslationError(
                    "翻译限流", retry_after=retry_after
                ) from exc
            raise TranslationError(
                f"翻译失败: {type(exc).__name__}: {exc}"
            ) from exc

        if self.json_response:
            content = _extract_json_text(content)
        return strip_trailing_period(clean_thinking(content))
