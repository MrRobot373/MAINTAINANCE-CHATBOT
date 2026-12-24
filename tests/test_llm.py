import json

import httpx
import pytest

from maintbot import llm
from maintbot.llm import LLMError, ModelClient, list_models

MESSAGES = [{"role": "user", "content": "q1"}, {"role": "assistant", "content": "a1"}]
OK = (
    'data: {"choices":[{"delta":{"role":"assistant","content":null}}]}\n\n'
    'data: {"choices":[{"delta":{"reasoning_content":"hmm"}}]}\n\n'
    'data: {"choices":[{"delta":{"content":"Hi"}}]}\n\ndata: {"choices":[]}\n\ndata: [DONE]\n\n'
)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda _: None)


def client(*responses, seen=None, **options):
    queue = list(responses)

    def handle(request):
        if seen is not None:
            seen.append(request)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return httpx.Response(item[0], text=item[1])

    http = httpx.Client(transport=httpx.MockTransport(handle))
    return ModelClient("https://host/v1", "secret", "m", http=http, **options)


def test_request_and_stream():
    seen = []
    assert list(client((200, OK), seen=seen).stream("sys", MESSAGES)) == ["Hi"]
    body = json.loads(seen[0].content)
    assert str(seen[0].url) == "https://host/v1/chat/completions"
    assert seen[0].headers["Authorization"] == "Bearer secret"
    assert [m["role"] for m in body["messages"]] == ["system", "user", "assistant"]
    assert body["chat_template_kwargs"] == {"enable_thinking": False}


def test_thinking_can_be_left_on():
    seen = []
    list(client((200, OK), seen=seen, think=True).stream("s", MESSAGES))
    assert "chat_template_kwargs" not in json.loads(seen[0].content)


def test_models_without_the_thinking_option_still_work():
    seen = []
    assert list(client((400, "unknown field"), (200, OK), seen=seen).stream("s", MESSAGES)) == ["Hi"]
    assert "chat_template_kwargs" not in json.loads(seen[1].content)


@pytest.mark.parametrize("failure", [(503, "busy"), httpx.ConnectError("down")])
def test_retries_once_then_succeeds(failure):
    assert list(client(failure, (200, OK)).stream("s", MESSAGES)) == ["Hi"]


@pytest.mark.parametrize(
    ("failures", "advice"),
    [
        ([(401, "x")], "rejected the API key"),
        ([(404, "x")], "model m is not available"),
        ([(429, "x")], "limit was reached"),
        ([(400, "x"), (400, "x")], "HTTP 400"),
        ([(503, "x"), (503, "x")], "HTTP 503"),
        ([httpx.ConnectError("a")] * 2, "could not be reached"),
        ([httpx.ReadTimeout("a")], "too slow"),
        ([(200, "data: {oops\n\n")], "broken answer"),
    ],
)
def test_failures_come_with_advice(failures, advice):
    with pytest.raises(LLMError) as caught:
        list(client(*failures).stream("s", MESSAGES))
    assert advice in caught.value.advice


def test_gives_up_on_a_model_that_only_thinks(monkeypatch):
    monkeypatch.setattr(llm, "FIRST_TEXT_SECONDS", -1)
    thinking = 'data: {"choices":[{"delta":{"reasoning_content":"hmm"}}]}\n\n'
    with pytest.raises(LLMError, match="No text"):
        list(client((200, thinking * 2)).stream("s", MESSAGES))


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [(200, '{"data":[{"id":"b"},{"id":"a"}]}', ["a", "b"]), (500, "", []), (200, "[]", []), (200, "junk", [])],
)
def test_list_models(status, body, expected):
    http = httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(status, text=body)))
    assert list_models("https://host/v1", "k", http) == expected
