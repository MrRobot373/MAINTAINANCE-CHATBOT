import json
import re
import shutil
from dataclasses import replace

import pytest

from maintbot.config import Config
from maintbot.web import create_app

PASSWORD = "correct-horse-1"  # noqa: S105


class FakeLLM:
    """Yields scripted items; an exception in the script is raised."""

    name = "fake"

    def __init__(self, *script):
        self.script = script
        self.calls = []

    def stream(self, system, messages):
        self.calls.append({"system": system, "messages": messages})
        for item in self.script:
            if isinstance(item, Exception):
                raise item
            yield item


def make_pdf(*pages: str) -> bytes:
    """A minimal PDF with one line of text per page."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", ""]
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    kids = []
    for text in pages:
        stream = f"BT /F1 12 Tf 40 700 Td ({text}) Tj ET"
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        kids.append(f"{len(objects) + 1} 0 R")
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Contents {len(objects)} 0 R "
            "/Resources << /Font << /F1 3 0 R >> >> >>"
        )
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = "%PDF-1.4\n", []
    for n, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n{body}\nendobj\n"
    table = "".join(f"{o:010} 00000 n \n" for o in offsets)
    size = len(objects) + 1
    out += f"xref\n0 {size}\n0000000000 65535 f \n{table}trailer\n<< /Size {size} /Root 1 0 R >>\n"
    return f"{out}startxref\n{out.index('xref')}\n%%EOF".encode()


class Browser:
    """A test client that signs in and sends the anti-forgery token like the real pages do."""

    def __init__(self, app, username=None, password=PASSWORD):
        self.app = app
        self.http = app.test_client()
        if username:
            self.signed_in = self.post("/login", username=username, password=password)

    def token(self) -> str:
        page = self.http.get("/login", follow_redirects=True).get_data(as_text=True)
        return re.search(r'name="csrf" content="(\w+)"', page)[1]

    def get(self, path, **kwargs):
        return self.http.get(path, **kwargs)

    def post(self, path, follow_redirects=False, **form):
        return self.http.post(path, data={"csrf_token": self.token(), **form}, follow_redirects=follow_redirects)

    def post_json(self, path, body):
        return self.http.post(path, json=body, headers={"X-CSRF-Token": self.token()})

    def ask(self, *contents, vehicle=1, **extra):
        """Send a conversation of alternating turns and return the (event, data) pairs."""
        roles = ("user", "assistant")
        messages = [{"role": roles[i % 2], "content": c} for i, c in enumerate(contents)]
        response = self.post_json(f"/api/vehicles/{vehicle}/chat", {"messages": messages, **extra})
        assert response.status_code == 200, response.text
        events = []
        for block in response.text.strip().split("\n\n"):
            event, data = block.split("\n", 1)
            events.append((event.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
        return events


@pytest.fixture(scope="session")
def template_dir(tmp_path_factory):
    """A data folder with one account per role, built once and copied for each test."""
    path = tmp_path_factory.mktemp("template")
    app = create_app(Config(data_dir=path, admin_username="admin", admin_password=PASSWORD), connect=lambda _: None)
    from maintbot import auth

    for role in ("worker", "technician", "engineer"):
        auth.create_user(app.extensions["db"], role, role.title(), role, PASSWORD, must_change=False)
    return path


@pytest.fixture
def config(template_dir, tmp_path):
    shutil.copytree(template_dir, tmp_path / "data")
    return Config(data_dir=tmp_path / "data", rate_limit_per_minute=100)


@pytest.fixture
def app_for(config):
    def make(llm=None, **settings):
        return create_app(replace(config, **settings), connect=lambda _: llm)

    return make


@pytest.fixture
def app(app_for):
    return app_for()


@pytest.fixture
def no_network(monkeypatch):
    monkeypatch.setattr("maintbot.views.admin.list_models", lambda *_: ["nvidia/one", "nvidia/two"])
