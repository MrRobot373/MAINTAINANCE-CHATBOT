import pytest

from maintbot import reset_password
from maintbot.config import Config
from maintbot.web import create_app
from tests.conftest import PASSWORD, Browser

NEW = {"name": "Asha", "username": "asha", "role": "technician", "password": "temporary-1"}


def test_everything_needs_an_account(app):
    visitor = Browser(app)
    for rule in app.url_map.iter_rules():
        if rule.endpoint in ("static", "health", "accounts.login", "vehicles.index"):
            continue
        path = rule.rule
        for argument in rule.arguments:
            path = path.replace(f"<int:{argument}>", "1")
        method = "POST" if "POST" in rule.methods else "GET"
        response = visitor.http.open(path, method=method)
        if path.startswith("/api/"):
            assert response.status_code == 401, path
        else:
            assert response.status_code == 302 and "/login" in response.location, path
    assert visitor.get("/healthz").status_code == 200


ADMIN_ONLY = ["/users", "/admin/keys", "/admin/context"]
ENGINEER_ONLY = ["/vehicles/new", "/vehicles/1/edit", "/api/vehicles/1/manuals"]


@pytest.mark.parametrize(
    ("role", "allowed"),
    [("worker", []), ("technician", []), ("engineer", ENGINEER_ONLY), ("admin", [*ENGINEER_ONLY, *ADMIN_ONLY])],
)
def test_pages_by_role(app, role, allowed, no_network):
    browser = Browser(app, role)
    for path in ["/", "/vehicles/1", "/profile"]:
        assert browser.get(path).status_code == 200
    for path in [*ENGINEER_ONLY, *ADMIN_ONLY]:
        assert browser.get(path).status_code == (200 if path in allowed else 403), path


def test_changes_by_role(app):
    engineer_posts = [
        "/vehicles",
        "/vehicles/samples",
        "/vehicles/1/edit",
        "/vehicles/1/delete",
        "/vehicles/1/manuals",
        "/vehicles/1/faults",
        "/vehicles/1/faults/1/delete",
        "/manuals/1/delete",
    ]
    admin_posts = [
        "/users",
        "/users/1/access",
        "/users/1/password",
        "/admin/keys",
        "/admin/keys/1/use",
        "/admin/keys/1/delete",
        "/admin/model",
        "/admin/test",
        "/admin/context",
        "/admin/context/preview",
    ]
    technician, engineer = Browser(app, "technician"), Browser(app, "engineer")
    for path in engineer_posts + admin_posts:
        assert technician.post(path).status_code == 403, path
    for path in admin_posts:
        assert engineer.post(path).status_code == 403, path


def test_posts_need_the_page_token(app):
    browser = Browser(app, "admin")
    assert browser.http.post("/users", data=NEW).status_code == 400
    assert browser.http.post("/api/vehicles/1/chat", json={}).status_code == 400


def test_wrong_password_and_unknown_user_look_the_same(app):
    pages = [Browser(app).post("/login", username=u, password="nope") for u in ("admin", "ghost")]
    assert [p.status_code for p in pages] == [401, 401]
    assert all("do not match" in p.text for p in pages)


def test_repeated_guesses_are_slowed(app):
    browser = Browser(app)
    codes = [browser.post("/login", username="admin", password="nope").status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]


@pytest.mark.parametrize("target", ["https://evil.example", "//evil.example", "/\\evil.example"])
def test_sign_in_does_not_redirect_elsewhere(app, target):
    response = Browser(app).post(f"/login?next={target}", username="worker", password=PASSWORD)
    assert response.location == "/"


def test_sign_in_returns_to_the_page_asked_for(app):
    browser = Browser(app)
    assert browser.get("/vehicles/1").location == "/login?next=/vehicles/1"
    assert browser.post("/login?next=/vehicles/1", username="worker", password=PASSWORD).location == "/vehicles/1"


def test_new_person_must_choose_a_password(app):
    admin = Browser(app, "admin")
    assert "Account created for Asha" in admin.post("/users", follow_redirects=True, **NEW).text
    asha = Browser(app, "asha", "temporary-1")
    assert asha.get("/vehicles/1").location == "/profile"
    change = {"current": "temporary-1", "new": "my-own-secret", "repeat": "my-own-secret"}
    assert asha.post("/profile/password", **change).location == "/"
    assert asha.get("/vehicles/1").status_code == 200
    assert Browser(app, "asha", "temporary-1").signed_in.status_code == 401


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"username": "ADMIN"}, "already taken"),
        ({"username": "a b"}, "letters, numbers"),
        ({"password": "short"}, "at least 10"),
        ({"role": "owner"}, "Choose a role"),
        ({"name": " "}, "Enter a name"),
    ],
)
def test_bad_accounts_are_refused(app, change, message):
    assert message in Browser(app, "admin").post("/users", follow_redirects=True, **{**NEW, **change}).text


def test_deactivating_signs_out_at_once(app):
    admin, worker = Browser(app, "admin"), Browser(app, "worker")
    worker_id = app.extensions["db"].one("SELECT id FROM users WHERE username = 'worker'")["id"]
    admin.post(f"/users/{worker_id}/access", role="worker")
    assert "/login" in worker.get("/profile").location
    assert Browser(app, "worker").signed_in.status_code == 401
    admin.post(f"/users/{worker_id}/access", role="worker", active="on")
    assert "/login" in worker.get("/profile").location  # the old session stays dead


def test_password_reset_signs_out(app):
    admin, worker = Browser(app, "admin"), Browser(app, "worker")
    worker_id = app.extensions["db"].one("SELECT id FROM users WHERE username = 'worker'")["id"]
    admin.post(f"/users/{worker_id}/password", password="temporary-2")
    assert "/login" in worker.get("/profile").location


def test_last_admin_cannot_be_removed(app):
    admin = Browser(app, "admin")
    for form in ({"role": "worker", "active": "on"}, {"role": "admin"}):
        assert "at least one active admin" in admin.post("/users/1/access", follow_redirects=True, **form).text
    assert admin.get("/users").status_code == 200


def test_profile_cannot_change_role(app):
    worker = Browser(app, "worker")
    page = worker.post("/profile", follow_redirects=True, name="Ravi", phone="555", role="admin").text
    assert "Ravi" in page and worker.get("/users").status_code == 403


def test_first_start_without_an_admin(tmp_path):
    app = create_app(Config(data_dir=tmp_path))
    assert "ADMIN_USERNAME" in Browser(app).get("/login").text
    assert (tmp_path / "secret_key").stat().st_mode & 0o077 == 0


def test_password_recovery_on_the_server(app, config, monkeypatch, capsys):
    monkeypatch.setenv("DATA_DIR", str(config.data_dir))
    app.extensions["db"].run("UPDATE users SET active = 0 WHERE username = 'admin'")
    assert reset_password.main(["nobody"]) == 1
    assert reset_password.main(["admin"]) == 0
    password = capsys.readouterr().out.strip().rsplit(" ", 1)[1]
    admin = Browser(app, "admin", password)
    assert admin.get("/users").location == "/profile"  # signed in, and must choose a new password
    monkeypatch.setenv("DATA_DIR", str(config.data_dir / "elsewhere"))
    assert reset_password.main(["admin"]) == 1


def test_visitors_see_the_landing_page_without_site_data(app):
    app.extensions["db"].run("UPDATE vehicles SET make = 'Private', notes = 'Private'")
    page = Browser(app).get("/")
    assert page.status_code == 200 and "Ask the manual" in page.text and "Private" not in page.text
    assert page.text.count('class="zone"') == 5
    assert "Private" in Browser(app, "worker").get("/").text  # signed-in people get their vehicles
