import io
import re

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
