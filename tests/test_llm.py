import json

import httpx
import pytest

from maintbot import llm
from maintbot.config import Config
from maintbot.llm import GeminiClient, LLMError, OpenAICompatibleClient, WebResults, create_client

MESSAGES = [{"role": "user", "content": "q1"}, {"role": "assistant", "content": "a1"}]


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda _: None)


def transport(*responses, seen=None):
    queue = list(responses)

    def handle(request):
        if seen is not None:
            seen.append(request)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        status, events = item
        body = events if isinstance(events, str) else "".join(f"data: {json.dumps(e)}\n\n" for e in events)
        return httpx.Response(status, text=body)

    return httpx.Client(transport=httpx.MockTransport(handle))


def gemini(*parts, **candidate):
    return {"candidates": [{"content": {"parts": list(parts)}, **candidate}]}


def test_gemini_request_and_stream():
    seen = []
    grounding = {
        "groundingChunks": [
            {"web": {"uri": "https://example.com", "title": "Example"}},
            {"web": {"uri": "javascript:alert(1)", "title": "bad"}},
        ],
        "searchEntryPoint": {"renderedContent": "<div>chips</div>"},
    }
    events = [
        gemini({"text": "thinking", "thought": True}, {"text": "Hel"}),
        gemini({"text": "lo"}, groundingMetadata=grounding),
    ]
    client = GeminiClient("secret", "gemini-x", transport((200, events), seen=seen))
    assert list(client.stream("sys", MESSAGES, web=True)) == [
        "Hel",
        "lo",
        WebResults([{"url": "https://example.com", "title": "Example"}], "<div>chips</div>"),
    ]
    request, body = seen[0], json.loads(seen[0].content)
    assert "secret" not in str(request.url) and request.headers["x-goog-api-key"] == "secret"
    assert request.url.path.endswith("/gemini-x:streamGenerateContent")
    assert [c["role"] for c in body["contents"]] == ["user", "model"]
    assert body["tools"] == [{"google_search": {}}]


def test_openai_compatible_stream():
    text = (
        'data: {"choices":[{"delta":{"role":"assistant","content":null}}]}\n\n'
        'data: {"choices":[{"delta":{"content":"Hi"}}]}\n\ndata: {"choices":[]}\n\ndata: [DONE]\n\n'
    )
    client = OpenAICompatibleClient("https://host/v1", "k", "m", transport((200, text)))
    assert list(client.stream("sys", MESSAGES)) == ["Hi"]


@pytest.mark.parametrize("failure", [(503, "busy"), httpx.ConnectError("down")])
def test_retries_once_then_succeeds(failure):
    client = GeminiClient("k", "m", transport(failure, (200, [gemini({"text": "ok"})])))
    assert list(client.stream("s", MESSAGES)) == ["ok"]


@pytest.mark.parametrize(
    "failures",
    [
        [(400, "bad key")],
        [(429, "quota")],
        [(503, "x"), (503, "x")],
        [httpx.ConnectError("a")] * 2,
        [(200, "data: {oops\n\n")],
    ],
)
def test_failures_become_llm_errors(failures):
    with pytest.raises(LLMError):
        list(GeminiClient("k", "m", transport(*failures)).stream("s", MESSAGES))


def test_provider_choice():
    assert create_client(Config()) is None
    assert isinstance(create_client(Config(gemini_api_key="k", llm_base_url="https://x")), GeminiClient)
    assert isinstance(create_client(Config(llm_base_url="https://x", llm_model="m")), OpenAICompatibleClient)
    with pytest.raises(ValueError, match="LLM_MODEL"):
        create_client(Config(llm_base_url="https://x"))


def test_gives_up_on_a_model_that_only_thinks(monkeypatch):
    monkeypatch.setattr(llm, "FIRST_TEXT_SECONDS", -1)
    thinking = gemini({"text": "hmm", "thought": True})
    with pytest.raises(LLMError, match="No text"):
        list(GeminiClient("k", "m", transport((200, [thinking, thinking]))).stream("s", MESSAGES))
