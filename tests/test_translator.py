# -*- coding: utf-8 -*-
import asyncio
from types import SimpleNamespace

import pytest

from src.translator import (
    TranslationAuthError,
    TranslationError,
    Translator,
    strip_trailing_period,
)


class FakeAPIError(Exception):
    def __init__(self, status_code, retry_after=None):
        super().__init__(f"status {status_code}")
        self.status_code = status_code
        if retry_after is not None:
            self.retry_after = retry_after


class FakeCompletions:
    def __init__(self, content="", error=None, delay=0):
        self.content = content
        self.error = error
        self.delay = delay
        self.last_kwargs = None

    async def create(self, **kwargs):
        self.last_kwargs = kwargs
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        return SimpleNamespace(
            choices=[
                SimpleNamespace(message=SimpleNamespace(content=self.content))
            ]
        )


class FakeClient:
    def __init__(self, content="", error=None, delay=0):
        self.chat = SimpleNamespace(
            completions=FakeCompletions(content, error, delay)
        )


def make_cfg(**overrides):
    translation = {
        "api_base": "https://api.deepseek.com",
        "api_key": "sk-test",
        "model": "deepseek-flash",
        "timeout_seconds": 1,
        "context_turns": 2,
        "max_tokens": 512,
        "temperature": 0.3,
        "thinking_style": "deepseek",
        "system_prompt": "translate",
    }
    translation.update(overrides)
    return {"translation": translation}


async def test_translate_success_with_fake_client():
    fake = FakeClient(content="你好")
    translator = Translator(make_cfg(), client=fake)
    assert await translator.translate("こんにちは", []) == "你好"
    kwargs = fake.chat.completions.last_kwargs
    assert kwargs["model"] == "deepseek-flash"
    assert kwargs["messages"][-1]["content"] == "こんにちは"
    assert kwargs["extra_body"] == {"thinking": {"type": "disabled"}}


async def test_thinking_style_off_omits_extra_body():
    fake = FakeClient(content="你好")
    translator = Translator(make_cfg(thinking_style="off"), client=fake)
    await translator.translate("テスト", [])
    assert "extra_body" not in fake.chat.completions.last_kwargs


async def test_context_turns_are_included():
    fake = FakeClient(content="好的")
    translator = Translator(make_cfg(context_turns=2), client=fake)
    context = [("a", "A"), ("b", "B"), ("c", "C"), ("d", "D")]
    await translator.translate("e", context)
    messages = fake.chat.completions.last_kwargs["messages"]
    contents = [item["content"] for item in messages]
    assert "c" in contents and "d" in contents
    assert "a" not in contents and "b" not in contents
    assert messages[-1]["content"] == "e"


async def test_context_turns_zero_omits_context():
    fake = FakeClient(content="好的")
    translator = Translator(make_cfg(context_turns=0), client=fake)
    await translator.translate("e", [("a", "A")])
    contents = [
        item["content"]
        for item in fake.chat.completions.last_kwargs["messages"]
    ]
    assert "a" not in contents
    assert contents[-1] == "e"


def test_proxy_is_used_for_any_profile_when_filled():
    translator = Translator(
        make_cfg(proxy="http://127.0.0.1:1080", model_profile="openai"),
        client=FakeClient(),
    )
    assert translator.proxy == "http://127.0.0.1:1080"


def test_proxy_is_not_limited_to_gemini_or_custom():
    translator = Translator(
        make_cfg(proxy="http://127.0.0.1:1080", model_profile="deepseek"),
        client=FakeClient(),
    )
    assert translator.proxy == "http://127.0.0.1:1080"


def test_empty_proxy_means_direct():
    translator = Translator(
        make_cfg(proxy="", model_profile="openai"), client=FakeClient()
    )
    assert translator.proxy == ""


def test_proxy_is_passed_to_async_http_client(monkeypatch):
    captured = {}

    class FakeHTTPClient:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    class FakeOpenAI:
        def __init__(self, **kwargs):
            captured["http_client"] = kwargs["http_client"]

    monkeypatch.setattr(
        "src.translator.httpx.AsyncClient", FakeHTTPClient
    )
    monkeypatch.setattr("src.translator.AsyncOpenAI", FakeOpenAI)
    Translator(
        make_cfg(proxy="http://127.0.0.1:1080", model_profile="openai")
    )
    assert captured["proxy"] == "http://127.0.0.1:1080"
    assert captured["trust_env"] is False


def test_strips_trailing_period_only():
    assert strip_trailing_period("世界。好。") == "世界。好"
    assert strip_trailing_period("世界.") == "世界."


async def test_empty_response_returns_empty():
    fake = FakeClient(content="")
    translator = Translator(make_cfg(), client=fake)
    assert await translator.translate("テスト", []) == ""


async def test_auth_error_raises_translation_auth_error():
    fake = FakeClient(error=FakeAPIError(401))
    translator = Translator(make_cfg(), client=fake)
    with pytest.raises(TranslationAuthError):
        await translator.translate("テスト", [])


async def test_not_found_model_raises_auth_error():
    fake = FakeClient(error=FakeAPIError(404))
    translator = Translator(make_cfg(), client=fake)
    with pytest.raises(TranslationAuthError):
        await translator.translate("テスト", [])


async def test_timeout_raises_translation_error():
    fake = FakeClient(delay=0.2)
    translator = Translator(make_cfg(timeout_seconds=0.05), client=fake)
    with pytest.raises(TranslationError):
        await translator.translate("テスト", [])


async def test_429_raises_transient_error():
    fake = FakeClient(error=FakeAPIError(429, retry_after=42))
    translator = Translator(make_cfg(), client=fake)
    with pytest.raises(TranslationError) as exc:
        await translator.translate("テスト", [])
    assert exc.value.retry_after == 42
