import sqlite3

import pytest

from maintbot.db import VERSION_1, Database
from maintbot.llm import LLMError
from maintbot.web import create_app
from tests.conftest import Browser, FakeLLM

KEY = "nvapi-abcdefghijklmnop1234"

pytestmark = pytest.mark.usefixtures("no_network")


@pytest.fixture
def admin(app):
    return Browser(app, "admin")


def store(app):
    return app.extensions["ai_settings"]


def add_key(admin, label="Main", key=KEY):
    return admin.post("/admin/keys", follow_redirects=True, label=label, key=key).text


def test_key_is_encrypted_and_never_shown(app, admin, config):
    page = add_key(admin)
    assert "Main" in page and "Ends in 1234" in page and KEY not in page
    assert store(app).active_key() == KEY
    app.extensions["db"].run("PRAGMA wal_checkpoint(TRUNCATE)")
    assert all(KEY.encode() not in f.read_bytes() for f in config.data_dir.iterdir() if f.is_file())


def test_switching_and_deleting_keys(app, admin):
    add_key(admin)
    add_key(admin, "Backup", "nvapi-second-key-0000")
    assert store(app).active_key() == "nvapi-second-key-0000"  # the newest is used
    first = next(k["id"] for k in store(app).api_keys() if k["label"] == "Main")
    admin.post(f"/admin/keys/{first}/use")
    assert store(app).active_key() == KEY
    admin.post(f"/admin/keys/{first}/delete")
    assert store(app).active_key() == ""
    assert admin.post("/admin/keys/99/use").status_code == 404


def test_server_key_is_the_fallback(app_for):
    app = app_for(api_key="nvapi-from-the-server")
    assert "Server key" in Browser(app, "admin").get("/admin/keys").text
    assert store(app).active_key() == "nvapi-from-the-server"
    add_key(Browser(app, "admin"))
    assert store(app).active_key() == KEY


@pytest.mark.parametrize(
    ("label", "key"), [("", KEY), ("x", "short"), ("x", "nvapi-with a space in it"), ("x", "é" * 20)]
)
def test_bad_keys_are_refused(app, admin, label, key):
    page = add_key(admin, label, key)
    assert 'role="alert"' in page and not store(app).api_keys()


def test_changed_secret_key_is_explained(admin, app_for):
    add_key(admin)
    page = Browser(app_for(secret_key="another-secret"), "admin").get("/admin/keys").text
    assert "cannot be read" in page


def test_saved_key_and_model_are_used(config, monkeypatch, admin):
    add_key(admin)
    admin.post("/admin/model", model="nvidia/two", think="on")
    made = []

    class Spy(FakeLLM):
        def __init__(self, *args):
            super().__init__("Answer")
            made.append(args)

    monkeypatch.setattr("maintbot.web.ModelClient", Spy)
    assert Browser(create_app(config), "worker").ask("bucket not moving")[-1][1] == {"mode": "model"}
    assert made[0][1:] == (KEY, "nvidia/two", True)


@pytest.mark.parametrize(
    ("script", "message"),
    [(("Yes",), "It works"), ((LLMError("x", "Key was refused."),), "Key was refused."), ((), "empty answer")],
)
def test_connection_test(admin, monkeypatch, script, message):
    assert "Add an API key first" in admin.post("/admin/test", follow_redirects=True).text
    add_key(admin)
    monkeypatch.setattr("maintbot.views.admin.ModelClient", lambda *_: FakeLLM(*script))
    assert message in admin.post("/admin/test", follow_redirects=True).text


def test_admin_sees_failures_that_users_do_not(app_for):
    app = app_for(FakeLLM(LLMError("HTTP 401", "NVIDIA rejected the API key.")), api_key=KEY)
    events = Browser(app, "worker").ask("bucket not moving")
    assert "rejected" not in str(events)
    page = Browser(app, "admin").get("/admin/keys").text
    assert "1 question today" in page and "1 today got no AI answer" in page and "rejected the API key" in page


CONTEXT = {"instructions": "Torque in Nm {only}.", "sources": "2", "strictness": "normal", "history": "2"}


def test_context_settings_shape_the_request(app_for):
    llm = FakeLLM("ok")
    app = app_for(llm)
    assert "Context saved" in Browser(app, "admin").post("/admin/context", follow_redirects=True, **CONTEXT).text
    app.extensions["db"].run("UPDATE vehicles SET notes = 'Left track replaced in May'")
    events = Browser(app, "worker").ask("one", "two", "three", "four", "engine overheating")
    assert len(events[0][1]["sources"]) == 2
    assert [m["content"] for m in llm.calls[0]["messages"]] == ["three", "four", "engine overheating"]
    assert "Torque in Nm {only}." in llm.calls[0]["system"]
    assert "Left track replaced in May" in llm.calls[0]["system"]


def test_history_always_starts_with_the_user(app_for):
    llm = FakeLLM("ok")
    app = app_for(llm)
    for history in ("0", "1"):
        Browser(app, "admin").post("/admin/context", **{**CONTEXT, "history": history})
        Browser(app, "worker").ask("one", "two", "engine overheating")
    assert [[m["content"] for m in c["messages"]] for c in llm.calls] == [["engine overheating"]] * 2


def test_strictness_changes_what_matches(app, admin):
    found = {}
    for level in ("loose", "strict"):
        admin.post("/admin/context", **{**CONTEXT, "sources": "12", "strictness": level})
        found[level] = len(admin.ask("arm feels bouncy and there is no cushioning")[0][1]["sources"])
    assert found["strict"] < found["loose"]


@pytest.mark.parametrize(
    "change",
    [{"sources": "99"}, {"sources": "x"}, {"strictness": "wild"}, {"history": ""}, {"instructions": "x" * 4001}],
)
def test_bad_context_is_refused(app, admin, change):
    page = admin.post("/admin/context", follow_redirects=True, **{**CONTEXT, **change}).text
    assert 'role="alert"' in page and "int()" not in page and store(app).ai().instructions == ""


def test_preview_shows_what_would_be_sent(admin):
    form = {"vehicle": "1", "role": "worker", "question": "engine overheating"}
    page = admin.post("/admin/context/preview", **form).text
    assert "Cooling: Radiator" in page and "% match" in page and "Do not give repair steps" in page
    assert "Choose a vehicle" in admin.post("/admin/context/preview", follow_redirects=True, question="x").text


def test_existing_databases_are_upgraded(tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as old:
        old.executescript(VERSION_1 + "PRAGMA user_version = 1;")
        old.execute("INSERT INTO vehicles (make, model, type) VALUES ('Tata', 'Ace', 'Truck')")
    db = Database(path)
    assert not db.is_new and db.one("SELECT model FROM vehicles")["model"] == "Ace"
    assert db.all("SELECT url FROM manuals") == [] and db.all("SELECT * FROM api_keys") == []
