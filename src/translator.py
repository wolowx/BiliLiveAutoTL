# -*- coding: utf-8 -*-
"""DeepSeek（OpenAI 兼容）翻译。"""

from __future__ import annotations

import asyncio
import logging

import httpx
from openai import AsyncOpenAI

log = logging.getLogger(__name__)

TRAILING_PERIODS = "。．"


class TranslationError(Exception):
    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class TranslationAuthError(TranslationError):
    pass


def strip_trailing_period(text: str) -> str:
    return text.rstrip(TRAILING_PERIODS).rstrip()


def _thinking_disable_body(style: str) -> dict:
    if style == "deepseek":
        return {"thinking": {"type": "disabled"}}
    if style == "qwen":
        return {"enable_thinking": False}
    if style == "vllm":
        return {"chat_template_kwargs": {"enable_thinking": False}}
    if style == "openai":
        return {"reasoning_effort": "none"}
    return {}


class Translator:
    def __init__(self, cfg: dict, client=None):
        tcfg = (cfg or {}).get("translation", {})
        self.api_base = str(tcfg.get("api_base", "https://api.deepseek.com"))
        self.api_key = str(tcfg.get("api_key", ""))
        self.model = str(tcfg.get("model", "deepseek-flash"))
        self.timeout = float(tcfg.get("timeout_seconds", 15))
        self.context_turns = int(tcfg.get("context_turns", 3))
        self.max_tokens = int(tcfg.get("max_tokens", 512))
        self.temperature = float(tcfg.get("temperature", 0.3))
        self.system_prompt = str(tcfg.get("system_prompt", "") or "")
        self.thinking_style = str(tcfg.get("thinking_style", "deepseek"))
        self.profile = str(tcfg.get("model_profile", "deepseek"))
        self.proxy = (
            str(tcfg.get("proxy") or "")
            if self.profile in ("gemini", "custom")
            else ""
        )
        self.extra_body = _thinking_disable_body(self.thinking_style)
        log.info("翻译模型：%s（%s）", self.model, self.api_base)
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

    def _build_messages(self, text: str, context: list[tuple[str, str]]) -> list[dict]:
        messages: list[dict] = []
        if self.system_prompt:
            messages.append({"role": "system", "content": self.system_prompt})
        turns = (
            context[-self.context_turns :]
            if self.context_turns > 0 and context
            else []
        )
        for source, translation in turns:
            messages.append({"role": "user", "content": source})
            messages.append({"role": "assistant", "content": translation})
        messages.append({"role": "user", "content": text})
        return messages

    async def translate(self, text: str, context: list[tuple[str, str]]) -> str:
        messages = self._build_messages(text, context or [])
        request = dict(
            model=self.model,
            messages=messages,
            max_tokens=self.max_tokens,
            temperature=self.temperature,
        )
        if self.extra_body:
            request["extra_body"] = self.extra_body
        try:
            response = await asyncio.wait_for(
                self.client.chat.completions.create(**request),
                timeout=self.timeout,
            )
        except asyncio.TimeoutError as exc:
            raise TranslationError("翻译超时") from exc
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

        try:
            content = response.choices[0].message.content or ""
        except (AttributeError, IndexError, TypeError):
            content = ""
        return strip_trailing_period(content.strip())
