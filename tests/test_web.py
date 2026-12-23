from dataclasses import replace

import pytest

from maintbot.llm import LLMError, WebResults
from maintbot.ratelimit import RateLimiter
from tests.conftest import FakeLLM


def text_of(events):
    return "".join(d["text"] for e, d in events if e == "token")


def test_pages_and_health(client_for):
    client = client_for()
    home = client.get("/")
    assert b"SY35U" in home.data and b'id="web"' not in home.data
    assert "script-src 'self'" in home.headers["Content-Security-Policy"]
    assert client.get("/healthz").json == {"status": "ok", "documents": 21, "model": None}
    assert len(client.get("/api/faults").json) == 21


def test_answers_from_records_without_a_model(client_for, ask):
    events = ask(client_for(), "engine is overheating")
    assert [e for e, _ in events] == ["sources", "token", "done"]
    answer = text_of(events)
    assert "[1]" in answer and answer.index("## Precautions") < answer.index("## Steps")
    assert events[-1][1] == {"mode": "records"}


def test_says_so_when_nothing_matches(client_for, ask):
    events = ask(client_for(), "what is the capital of France")
    assert events[0][1]["sources"] == [] and "No fault record matches" in text_of(events)


def test_model_answer_is_grounded_and_streamed(client_for, ask):
    llm = FakeLLM("Check ", "[1]")
    events = ask(client_for(llm), "bucket not moving", "Is the lock lever off?", "yes")
    assert text_of(events) == "Check [1]" and events[-1][1] == {"mode": "model"}
    call = llm.calls[0]
    assert "Boom/stick/bucket not moving" in call["system"]
    assert [m["role"] for m in call["messages"]] == ["user", "assistant", "user"]


def test_braces_in_questions_are_safe(client_for, ask):
    assert text_of(ask(client_for(FakeLLM("ok")), "bucket {not} moving {0}")) == "ok"


@pytest.mark.parametrize("script", [(LLMError("secret detail"),), (), ("  ",)])
def test_falls_back_to_records_when_the_model_fails(client_for, ask, script):
    events = ask(client_for(FakeLLM(*script)), "bucket not moving")
    assert "## Likely issue" in text_of(events) and events[-1][1] == {"mode": "records"}
    assert "secret detail" not in str(events)


def test_reports_an_interrupted_answer(client_for, ask):
    events = ask(client_for(FakeLLM("Start", LLMError("dropped"))), "bucket not moving")
    assert [e for e, _ in events] == ["sources", "token", "error", "done"]
    assert text_of(events) == "Start"


def test_web_search_needs_support_setting_and_consent(client_for, ask, config):
    llm = FakeLLM("ok", WebResults([{"url": "https://e.com", "title": "E"}], "<b>x</b>"), supports_web=True)
    client = client_for(llm)
    assert b'id="web"' in client.get("/").data
    assert "web" in dict(ask(client, "bucket not moving", web=True))
    ask(client, "bucket not moving")
    ask(client_for(llm, replace(config, web_search=False)), "bucket not moving", web=True)
    assert [c["web"] for c in llm.calls] == [True, False, False]


def test_translates_other_scripts_before_searching(client_for, ask):
    llm = FakeLLM("the engine is overheating")
    events = ask(client_for(llm), "इंजन बहुत गरम हो रहा है")
    assert len(llm.calls) == 2 and events[0][1]["sources"]


@pytest.mark.parametrize(
    "body",
    [
        [],
        {},
        {"messages": []},
        {"messages": ["hi"]},
        {"messages": [{"role": "system", "content": "x"}]},
        {"messages": [{"role": "user", "content": 5}]},
        {"messages": [{"role": "user", "content": "  "}]},
        {"messages": [{"role": "assistant", "content": "x"}]},
        {"messages": [{"role": "user", "content": "x" * 2001}]},
    ],
)
def test_rejects_bad_requests(client_for, body):
    response = client_for().post("/api/chat", json=body)
    assert response.status_code == 400 and response.json["error"]


def test_other_http_errors_are_json(client_for):
    client = client_for()
    assert client.post("/api/chat", data="x").status_code == 415
    assert client.post("/api/chat", json={"x": "y" * 300_000}).status_code == 413
    assert client.get("/nope").json["error"]


def test_rate_limit_response(client_for, config):
    client = client_for(settings=replace(config, rate_limit_per_minute=1))
    body = {"messages": [{"role": "user", "content": "bucket not moving"}]}
    assert client.post("/api/chat", json=body).status_code == 200
    blocked = client.post("/api/chat", json=body)
    assert blocked.status_code == 429 and int(blocked.headers["Retry-After"]) > 0


def test_rate_limiter_windows():
    now = [0.0]
    limiter = RateLimiter(per_minute=2, per_day=3, clock=lambda: now[0])
    assert [limiter.check("a"), limiter.check("a")] == [0, 0]
    assert limiter.check("a") > 0
    assert limiter.check("b") == 0
    now[0] = 61
    assert limiter.check("a") > 60  # the daily cap is shared by everyone
    now[0] = 86401
    assert limiter.check("a") == 0
