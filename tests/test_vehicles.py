import hashlib
import io
import json
import re
from contextlib import contextmanager

import httpx
import pytest
from PIL import Image

from maintbot.library import MAX_ATTEMPTS
from tests.conftest import Browser, make_pdf

LOADER = {"make": "JCB", "model": "3DX", "type": "Backhoe loader", "notes": ""}


def picture(kind="PNG", mode="RGB", size=(2000, 1000)):
    data = io.BytesIO()
    Image.new(mode, size).save(data, kind)
    data.seek(0)
    return data


@pytest.fixture
def engineer(app):
    return Browser(app, "engineer")


@pytest.fixture
def loader(engineer):
    location = engineer.post("/vehicles", **LOADER).location
    return int(re.search(r"/vehicles/(\d+)/edit", location)[1])


def upload(browser, vehicle, data, name="service_manual.pdf", title=""):
    response = browser.post(f"/vehicles/{vehicle}/manuals", file=(io.BytesIO(data), name), title=title)
    browser.app.extensions["library"].wait()
    return response


def test_bundled_vehicle_is_listed(app):
    page = Browser(app, "worker").get("/").text
    assert "SANY SY35U" in page and "21 fault records" in page
    assert Browser(app, "worker").get("/vehicles/1/image").mimetype == "image/webp"


def test_add_and_filter_vehicles(engineer, loader):
    assert "JCB 3DX" in engineer.get("/").text
    assert "JCB 3DX" not in engineer.get("/?type=Mini+excavator").text


@pytest.mark.parametrize(
    ("change", "message"),
    [({"model": ""}, "Enter the make"), ({"make": "sany", "model": "SY35U", "type": "x" * 61}, "Shorten the type")],
)
def test_bad_details_are_refused_and_kept_in_the_form(engineer, change, message):
    response = engineer.post("/vehicles", **{**LOADER, "notes": "keep me", **change})
    assert response.status_code == 400 and message in response.text and "keep me" in response.text


def test_same_vehicle_twice_is_refused(engineer, loader):
    assert "already in the list" in engineer.post("/vehicles", **LOADER).text


def test_picture_is_resized_and_replaced(app, engineer):
    images = app.extensions["library"].images
    engineer.post("/vehicles/1/edit", **LOADER, image=(picture(), "x.png"))
    (saved,) = images.iterdir()
    with Image.open(saved) as image:
        assert image.format == "WEBP" and image.size == (1200, 600)
    assert saved.name.startswith("photo-")
    assert app.extensions["db"].one("SELECT hotspots FROM vehicles WHERE id = 1")["hotspots"] == "[]"


@pytest.mark.parametrize("data", [b"<svg onload='alert(1)'/>", b"\x89PNG\r\n\x1a\nbroken", b""])
def test_bad_pictures_are_refused(app, engineer, data):
    response = engineer.post("/vehicles", **LOADER, image=(io.BytesIO(data), "x.png"))
    assert response.status_code == 400 and "could not be read" in response.text
    assert len(list(app.extensions["library"].images.iterdir())) == 1


def test_manual_is_searched_only_for_its_vehicle(app, engineer, loader):
    pages = ["General information about the machine", "Tighten the loader arm pivot bolt to 210 Nm"]
    assert upload(engineer, loader, make_pdf(*pages)).status_code == 302
    worker = Browser(app, "worker")
    question = "loader arm pivot bolt torque"
    source = worker.ask(question, vehicle=loader)[0][1]["sources"][0]
    assert source["title"] == "service manual, page 2" and "210 Nm" in source["text"]
    manual = source["fields"]["manual"]
    assert worker.get(f"/manuals/{manual}/pages/2").mimetype == "image/webp"
    assert worker.get(f"/manuals/{manual}/pages/3").status_code == 404
    assert worker.get(f"/manuals/{manual}").mimetype == "application/pdf"
    assert all(s["kind"] == "fault" for s in worker.ask(question, vehicle=1)[0][1]["sources"])


def test_deleting_removes_knowledge_and_files(app, engineer, loader):
    files = app.extensions["library"].files
    upload(engineer, loader, make_pdf("Grease the loader arm pivot daily"))
    assert engineer.ask("grease the loader arm", vehicle=loader)[0][1]["sources"]
    engineer.post("/manuals/1/delete")
    assert not engineer.ask("grease the loader arm", vehicle=loader)[0][1]["sources"]
    assert not list(files.iterdir())
    upload(engineer, loader, b"Grease daily", name="notes.md")
    engineer.post(f"/vehicles/{loader}/delete")
    assert not list(files.iterdir())
    assert engineer.get(f"/vehicles/{loader}").status_code == 404


def test_unreadable_manuals_explain_themselves(engineer, loader):
    scan = io.BytesIO()
    Image.new("RGB", (100, 100)).save(scan, "PDF")
    upload(engineer, loader, scan.getvalue(), title="Scan")
    upload(engineer, loader, b"junk", title="Junk")
    page = engineer.get(f"/vehicles/{loader}/edit").text
    assert "text recognition (OCR)" in page and "not a readable PDF" in page
    assert upload(engineer, loader, b"x", name="setup.exe").status_code == 400


def test_partly_scanned_manual_says_how_much_is_missing(engineer, loader):
    upload(engineer, loader, make_pdf("Real text here", ""))
    assert "1 of 2 pages have no readable text" in engineer.get(f"/vehicles/{loader}/edit").text


def test_text_manuals_are_never_served_as_html(engineer, loader):
    upload(engineer, loader, b"<script>alert(1)</script>", name="x.md")
    assert engineer.get("/manuals/1").mimetype == "text/plain"


def test_interrupted_indexing_resumes_but_not_forever(app_for, engineer, loader):
    upload(engineer, loader, make_pdf("Grease the loader arm pivot daily"))
    db = engineer.app.extensions["db"]
    db.run("UPDATE manuals SET status = 'processing', attempts = 1")
    restarted = app_for()
    restarted.extensions["library"].wait()
    assert db.one("SELECT status FROM manuals")["status"] == "ready"
    assert db.one("SELECT count(*) FROM chunks")[0] == 1
    db.run("UPDATE manuals SET status = 'processing', attempts = ?", MAX_ATTEMPTS)
    app_for().extensions["library"].wait()
    assert db.one("SELECT status FROM manuals")["status"] == "failed"


def test_fault_records_are_added_searched_and_deleted(engineer, loader):
    fault = {"system": "Brakes", "part": "Pedal", "symptom": "Brake pedal feels spongy", "inspection": "Check for air"}
    assert "Fill in action" in engineer.post(f"/vehicles/{loader}/faults", **fault).text
    engineer.post(f"/vehicles/{loader}/faults", **fault, action="Bleed the brakes")
    source = engineer.ask("spongy brakes", vehicle=loader)[0][1]["sources"][0]
    assert source["fields"]["action"] == "Bleed the brakes"
    fault_id = int(source["id"].removeprefix("FR-"))
    engineer.post(f"/vehicles/1/faults/{fault_id}/delete")  # another vehicle's page cannot delete it
    assert engineer.ask("spongy brakes", vehicle=loader)[0][1]["sources"]
    engineer.post(f"/vehicles/{loader}/faults/{fault_id}/delete")
    assert not engineer.ask("spongy brakes", vehicle=loader)[0][1]["sources"]


def test_large_uploads_are_limited(app_for):
    browser = Browser(app_for(max_upload_mb=1), "engineer")
    assert upload(browser, 1, b"x" * 400_000, name="ok.txt").status_code == 302
    response = upload(browser, 1, b"x" * 1_100_000)
    assert response.status_code == 413 and "limit is 1 MB" in response.text


def test_several_manuals_at_once(app, engineer, loader):
    files = [(io.BytesIO(make_pdf(f"Part {n} of the loader")), f"part_{n}.pdf") for n in range(3)]
    page = engineer.post(f"/vehicles/{loader}/manuals", file=files, title="Ignored", follow_redirects=True).text
    assert "3 manuals uploaded" in page and "part 2" in page and "Ignored" not in page
    mixed = [(io.BytesIO(b"x"), "good.txt"), (io.BytesIO(b"x"), "bad.exe")]
    response = engineer.post(f"/vehicles/{loader}/manuals", file=mixed)
    assert response.status_code == 400 and "bad.exe cannot be used" in response.text
    assert app.extensions["db"].one("SELECT count(*) FROM manuals")[0] == 3  # all or nothing


@pytest.fixture
def add_sample(app, tmp_path, monkeypatch):
    """Add one sample vehicle whose manual is served by a stand-in for the internet."""

    def add(served: bytes, expected: bytes, status=200):
        @contextmanager
        def stream(method, url, **_):
            transport = httpx.MockTransport(lambda _: httpx.Response(status, content=served))
            with httpx.Client(transport=transport) as client, client.stream(method, url) as response:
                yield response

        monkeypatch.setattr("maintbot.library.httpx.stream", stream)
        manual = {"title": "Guide", "url": "https://x/m.pdf", "sha256": hashlib.sha256(expected).hexdigest()}
        vehicle = {"make": "Hero", "model": "Splendor", "type": "Motorcycle", "notes": "", "image": "a.png"}
        (tmp_path / "a.png").write_bytes(picture().read())
        (tmp_path / "samples.json").write_text(json.dumps([{**vehicle, "manuals": [manual]}]))
        library = app.extensions["library"]
        added = library.add_samples(tmp_path)
        library.wait()
        return added

    return add


def test_sample_manual_is_downloaded_and_searchable(app, engineer, add_sample):
    pdf = make_pdf("Adjust the valve clearance with the engine cold")
    assert add_sample(pdf, pdf) == 1
    assert add_sample(pdf, pdf) == 0  # already there
    assert engineer.ask("valve clearance", vehicle=2)[0][1]["sources"][0]["title"] == "Guide, page 1"


@pytest.mark.parametrize(("status", "message"), [(200, "not the expected one"), (503, "download failed")])
def test_bad_downloads_are_not_used(app, add_sample, status, message):
    add_sample(make_pdf("Something else"), b"the real file", status)
    manual = app.extensions["db"].one("SELECT status, note FROM manuals")
    assert manual["status"] == "failed" and message in manual["note"]
    assert not list(app.extensions["library"].files.iterdir())


def test_bundled_samples_are_complete(app):
    seed_dir = app.extensions["settings"].seed_dir
    for sample in json.loads((seed_dir / "samples.json").read_text()):
        with Image.open(seed_dir / sample["image"]) as image:
            assert image.mode == "RGBA"
        for manual in sample["manuals"]:
            assert manual["url"].startswith("https://") and len(manual["sha256"]) == 64
