# -*- coding: utf-8 -*-
import asyncio
from types import SimpleNamespace

import pytest

from src.translator import (
    TranslationAuthError,
    TranslationError,
    Translator,
    clean_thinking,
    strip_trailing_period,
)


class FakeAPIError(Exception):
    def __init__(self, status_code, retry_after=None):
        super().__init__(f"status {status_code}")
        self.status_code = status_code
        if retry_after is not None:
            self.retry_after = retry_after


class FakeStream:
    def __init__(self, chunks):
        self._chunks = list(chunks)
        self._index = 0

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self._index >= len(self._chunks):
            raise StopAsyncIteration
        content = self._chunks[self._index]
        self._index += 1
        return SimpleNamespace(
            choices=[SimpleNamespace(delta=SimpleNamespace(content=content))]
        )


class FakeCompletions:
    def __init__(
        self, content="", error=None, delay=0, stream_chunks=None
    ):
        self.content = content
        self.error = error
        self.delay = delay
        self.stream_chunks = stream_chunks
        self.last_kwargs = None

    async def create(self, **kwargs):
        self.last_kwargs = kwargs
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error:
            raise self.error
        if kwargs.get("stream"):
            return FakeStream(self.stream_chunks or [])
        return SimpleNamespace(
            choices=[
                SimpleNamespace(message=SimpleNamespace(content=self.content))
            ]
        )


class FakeClient:
    def __init__(
        self, content="", error=None, delay=0, stream_chunks=None
    ):
        self.chat = SimpleNamespace(
            completions=FakeCompletions(
                content, error, delay, stream_chunks
            )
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


async def test_auto_thinking_uses_qwen_style_for_siliconflow():
    fake = FakeClient(content="你好")
    translator = Translator(
        make_cfg(
            api_base="https://api.siliconflow.cn/v1",
            model="deepseek-ai/DeepSeek-V4.1-Flash",
            thinking_style="auto",
        ),
        client=fake,
    )
    await translator.translate("テスト", [])
    assert fake.chat.completions.last_kwargs["extra_body"] == {
        "enable_thinking": False
    }


async def test_auto_thinking_uses_deepseek_style_for_deepseek_endpoint():
    fake = FakeClient(content="你好")
    translator = Translator(
        make_cfg(
            api_base="https://api.deepseek.com",
            model="deepseek-flash",
            thinking_style="auto",
        ),
        client=fake,
    )
    await translator.translate("テスト", [])
    assert fake.chat.completions.last_kwargs["extra_body"] == {
        "thinking": {"type": "disabled"}
    }


async def test_auto_thinking_does_not_send_for_official_openai():
    fake = FakeClient(content="你好")
    translator = Translator(
        make_cfg(
            api_base="https://api.openai.com/v1",
            model="gpt-4o-mini",
            thinking_style="auto",
        ),
        client=fake,
    )
    await translator.translate("テスト", [])
    assert "extra_body" not in fake.chat.completions.last_kwargs


async def test_no_system_role_merges_prompt_into_user_message():
    fake = FakeClient(content="你好")
    translator = Translator(
        make_cfg(
            system_prompt="translate",
            no_system_role=True,
            context_turns=1,
        ),
        client=fake,
    )
    await translator.translate("e", [("a", "A")])
    messages = fake.chat.completions.last_kwargs["messages"]
    assert [item["role"] for item in messages] == ["user", "assistant", "user"]
    assert messages[-1]["content"].startswith("translate")
    assert messages[-1]["content"].endswith("e")


async def test_json_response_requests_schema_and_extracts_t():
    fake = FakeClient(content='{"t": "你好"}')
    translator = Translator(
        make_cfg(json_response=True, streaming=True), client=fake
    )
    assert await translator.translate("テスト", []) == "你好"
    kwargs = fake.chat.completions.last_kwargs
    assert kwargs["response_format"]["type"] == "json_schema"
    assert "stream" not in kwargs
    assert "JSON" in kwargs["messages"][0]["content"]


async def test_streaming_accumulates_content_chunks():
    fake = FakeClient(stream_chunks=["你", "好", "。"])
    translator = Translator(make_cfg(streaming=True), client=fake)
    assert await translator.translate("テスト", []) == "你好"
    assert fake.chat.completions.last_kwargs["stream"] is True


async def test_legacy_config_does_not_stream_by_default():
    fake = FakeClient(content="你好")
    translator = Translator(make_cfg(), client=fake)
    await translator.translate("テスト", [])
    assert "stream" not in fake.chat.completions.last_kwargs


def test_apply_hot_updates_translation_parameters():
    translator = Translator(make_cfg(), client=object())
    translator.apply_hot(
        {
            "temperature": 0.9,
            "context_turns": 0,
            "thinking_style": "off",
            "streaming": False,
            "json_response": True,
            "no_system_role": True,
        }
    )
    assert translator.temperature == 0.9
    assert translator.context_turns == 0
    assert translator.thinking_style == "off"
    assert translator.streaming is False
    assert translator.json_response is True
    assert translator.no_system_role is True


def test_clean_thinking_strips_trailing_tag():
    assert clean_thinking("译文\n</think>") == "译文"


def test_clean_thinking_keeps_final_answer_after_tag():
    assert clean_thinking("draft\n</think>final") == "final"


def test_clean_thinking_drops_tag_only():
    assert clean_thinking("</think>") == ""


def test_clean_thinking_strips_think_block():
    assert clean_thinking("<think>reasoning</think>译文") == "译文"


def test_clean_thinking_keeps_normal_text():
    assert clean_thinking("正常译文") == "正常译文"


async def test_translate_cleans_think_tag_non_stream():
    fake = FakeClient(content="译文\n</think>")
    translator = Translator(make_cfg(), client=fake)
    assert await translator.translate("テスト", []) == "译文"


async def test_translate_cleans_think_tag_stream():
    fake = FakeClient(stream_chunks=["我觉得", "\n</think>", "我觉得"])
    translator = Translator(make_cfg(streaming=True), client=fake)
    assert await translator.translate("テスト", []) == "我觉得"


async def test_translate_tag_only_returns_empty():
    fake = FakeClient(content="</think>")
    translator = Translator(make_cfg(), client=fake)
    assert await translator.translate("テスト", []) == ""
