import pytest

from maintbot.llm import LLMError, WebResults
from maintbot.ratelimit import RateLimiter
from tests.conftest import Browser, FakeLLM


def text_of(events):
    return "".join(d["text"] for e, d in events if e == "token")


def test_chat_page(app):
    page = Browser(app, "worker").get("/vehicles/1")
    assert b"SY35U" in page.data and b'id="web"' not in page.data
    assert "script-src 'self'" in page.headers["Content-Security-Policy"]


def test_answers_from_records_without_a_model(app):
    events = Browser(app, "technician").ask("engine is overheating")
    assert [e for e, _ in events] == ["sources", "token", "done"]
    answer = text_of(events)
    assert "[1]" in answer and answer.index("## Precautions") < answer.index("## Steps")
    assert events[-1][1] == {"mode": "records"}


def test_says_so_when_nothing_matches(app):
    events = Browser(app, "worker").ask("what is the capital of France")
    assert events[0][1]["sources"] == [] and "matches that" in text_of(events)


def test_model_answer_is_grounded_and_streamed(app_for):
    llm = FakeLLM("Check ", "[1]")
    events = Browser(app_for(llm), "technician").ask("bucket not moving", "Is the lock lever off?", "yes {0}")
    assert text_of(events) == "Check [1]" and events[-1][1] == {"mode": "model"}
    call = llm.calls[0]
    assert "Boom/stick/bucket not moving" in call["system"] and "SANY SY35U (Mini excavator)" in call["system"]
    assert [m["role"] for m in call["messages"]] == ["user", "assistant", "user"]


def test_guidance_depends_on_role(app_for):
    llm = FakeLLM("ok")
    app = app_for(llm)
    for role in ("worker", "technician", "engineer", "admin"):
        Browser(app, role).ask("bucket not moving")
    worker, technician, engineer, admin = (c["system"] for c in llm.calls)
    assert "Do not give repair steps" in worker and "Do not give repair steps" not in technician
    assert "root cause" in engineer and engineer == admin
    fallback = text_of(Browser(app_for(), "worker").ask("bucket not moving"))
    assert "Report this to a technician" in fallback


@pytest.mark.parametrize("script", [(LLMError("secret detail"),), (), ("  ",)])
def test_falls_back_to_records_when_the_model_fails(app_for, script):
    events = Browser(app_for(FakeLLM(*script)), "technician").ask("bucket not moving")
    assert "## Likely issue" in text_of(events) and events[-1][1] == {"mode": "records"}
    assert "secret detail" not in str(events)


def test_reports_an_interrupted_answer(app_for):
    events = Browser(app_for(FakeLLM("Start", LLMError("dropped"))), "worker").ask("bucket not moving")
    assert [e for e, _ in events] == ["sources", "token", "error", "done"]


def test_web_search_needs_support_setting_and_consent(app_for):
    llm = FakeLLM("ok", WebResults([{"url": "https://e.com", "title": "E"}], "<b>x</b>"), supports_web=True)
    browser = Browser(app_for(llm), "worker")
    assert b'id="web"' in browser.get("/vehicles/1").data
    assert "web" in dict(browser.ask("bucket not moving", web=True))
    browser.ask("bucket not moving")
    Browser(app_for(llm, web_search=False), "worker").ask("bucket not moving", web=True)
    assert [c["web"] for c in llm.calls] == [True, False, False]


def test_translates_other_scripts_before_searching(app_for):
    llm = FakeLLM("the engine is overheating")
    events = Browser(app_for(llm), "worker").ask("इंजन बहुत गरम हो रहा है")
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
def test_rejects_bad_requests(app, body):
    response = Browser(app, "worker").post_json("/api/vehicles/1/chat", body)
    assert response.status_code == 400 and response.json["error"]


def test_other_api_errors_are_json(app):
    browser = Browser(app, "worker")
    ok = {"messages": [{"role": "user", "content": "hi"}]}
    assert browser.post_json("/api/vehicles/99/chat", ok).status_code == 404
    assert browser.post_json("/api/vehicles/1/chat", {"x": "y" * 300_000}).status_code == 413
    assert browser.post_json("/api/nope", {}).json["error"]


def test_rate_limit_is_per_user(app_for):
    app = app_for(rate_limit_per_minute=1)
    body = {"messages": [{"role": "user", "content": "bucket not moving"}]}
    worker = Browser(app, "worker")
    assert worker.post_json("/api/vehicles/1/chat", body).status_code == 200
    blocked = worker.post_json("/api/vehicles/1/chat", body)
    assert blocked.status_code == 429 and int(blocked.headers["Retry-After"]) > 0
    assert Browser(app, "engineer").post_json("/api/vehicles/1/chat", body).status_code == 200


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
