"""Gemini client and JSON reply parsing (HTTP mocked; no API key or network needed)."""

from __future__ import annotations

import json

import httpx
import pytest

from wikipulse.ai.llm import GeminiClient, LLMError, parse_json_reply


def test_parse_json_reply_tolerates_fences_and_prose():
    assert parse_json_reply('{"a": 1}') == {"a": 1}
    assert parse_json_reply('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json_reply('Sure! Here it is: {"a": {"b": 2}} Hope that helps.') == {"a": {"b": 2}}
    with pytest.raises(LLMError):
        parse_json_reply("no json here")
    with pytest.raises(LLMError):
        parse_json_reply("[1, 2]")


def gemini(handler, **kw):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return GeminiClient("test-key", "gemini-test", http, sleep=lambda s: None, **kw)


def ok_body(text, **usage):
    return {
        "candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}],
        "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 40, **usage},
        "modelVersion": "gemini-test-001",
    }


def test_request_shape_and_key_in_header_not_url():
    seen = {}

    def handler(req: httpx.Request):
        seen["url"] = str(req.url)
        seen["key"] = req.headers.get("x-goog-api-key")
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json=ok_body('{"explanation": "x"}'))

    reply = gemini(handler).generate_json("SYSTEM", "PROMPT")
    assert seen["url"] == (
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-test:generateContent"
    )
    assert "test-key" not in seen["url"] and seen["key"] == "test-key"
    body = seen["body"]
    assert body["systemInstruction"]["parts"][0]["text"] == "SYSTEM"
    assert body["contents"][0]["parts"][0]["text"] == "PROMPT"
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    assert reply.data == {"explanation": "x"}
    assert (reply.model, reply.input_tokens, reply.output_tokens) == ("gemini-test-001", 120, 40)


def test_retries_429_then_succeeds():
    calls = []

    def handler(req):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "1"}, json={})
        return httpx.Response(200, json=ok_body('{"ok": true}'))

    assert gemini(handler).generate_json("s", "p").data == {"ok": True}
    assert len(calls) == 2


def test_errors_are_llm_errors_without_leaking_the_key():
    def bad_key(req):
        return httpx.Response(400, json={"error": {"message": "API key not valid"}})

    with pytest.raises(LLMError) as exc:
        gemini(bad_key).generate_json("s", "p")
    assert "400" in str(exc.value) and "test-key" not in str(exc.value)

    def blocked(req):
        return httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}})

    with pytest.raises(LLMError, match="SAFETY"):
        gemini(blocked).generate_json("s", "p")

    def always_503(req):
        return httpx.Response(503, json={})

    with pytest.raises(LLMError, match="still failing"):
        gemini(always_503, max_retries=1).generate_json("s", "p")


def test_thought_parts_are_ignored():
    body = ok_body("")
    body["candidates"][0]["content"]["parts"] = [
        {"text": "thinking...", "thought": True},
        {"text": '{"title": "Storm"}'},
    ]
    assert gemini(lambda r: httpx.Response(200, json=body)).generate_json("s", "p").data == {
        "title": "Storm"
    }


def test_settings_keep_the_key_out_of_repr(monkeypatch):
    from wikipulse.config import load_settings

    monkeypatch.setenv("GEMINI_API_KEY", "secret-value")
    s = load_settings()
    assert s.gemini_api_key == "secret-value" and "secret-value" not in repr(s)


def test_list_models_pages_and_keeps_generate_content_models():
    pages = {
        None: {"models": [
            {"name": "models/gemini-a-flash", "supportedGenerationMethods": ["generateContent"]},
            {"name": "models/embedding-x", "supportedGenerationMethods": ["embedContent"]},
        ], "nextPageToken": "p2"},
        "p2": {"models": [
            {"name": "models/gemini-b-flash-lite",
             "supportedGenerationMethods": ["generateContent", "countTokens"]},
        ]},
    }  # fmt: skip

    def handler(req):
        assert req.headers["x-goog-api-key"] == "test-key"
        return httpx.Response(200, json=pages[req.url.params.get("pageToken")])

    assert gemini(handler).list_models() == ["gemini-a-flash", "gemini-b-flash-lite"]
