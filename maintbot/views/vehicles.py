"""Vehicle list, and the pages where engineers manage vehicles, manuals and fault records."""

import io
import json
import sqlite3

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    send_from_directory,
    url_for,
)

from ..auth import requires
from ..knowledge import load_faults, render_page

blueprint = Blueprint("vehicles", __name__)

TYPES = (
    "Car",
    "Motorcycle",
    "Scooter",
    "Auto rickshaw",
    "Van",
    "Pickup",
    "Bus",
    "Truck",
    "Dump truck",
    "Tractor",
    "Excavator",
    "Mini excavator",
    "Backhoe loader",
    "Wheel loader",
    "Skid steer loader",
    "Bulldozer",
    "Motor grader",
    "Road roller",
    "Crane",
    "Forklift",
    "Generator",
)
LIMITS = {"make": 60, "model": 60, "type": 60, "notes": 1000}


def _db():
    return current_app.extensions["db"]


def _library():
    return current_app.extensions["library"]


def vehicle_or_404(vehicle_id: int):
    return _db().one("SELECT * FROM vehicles WHERE id = ?", vehicle_id) or abort(404, "That vehicle does not exist.")


def _manual_or_404(manual_id: int):
    return _db().one("SELECT * FROM manuals WHERE id = ?", manual_id) or abort(404, "That manual does not exist.")


# The fault shown for each clickable area on the landing page, by part.
LANDING_PARTS = ("Radiator", "Alternator", "Actuator", "Flow Setting", "Gearbox")


def landing():
    """The public page. It uses only files that ship with the app, never the site's own data."""
    directory = current_app.extensions["settings"].seed_dir
    zones = json.loads((directory / "vehicle.json").read_text(encoding="utf-8"))["hotspots"]
    faults = {f["part"]: f for f in load_faults(directory / "faults.json")}
    demo = [{**zone, "fault": faults[part]} for zone, part in zip(zones, LANDING_PARTS, strict=True)]
    return render_template("landing.html", demo=demo)


@blueprint.get("/")
def index():
    if g.user is None:
        return landing()
    vehicles = _db().all(
        "SELECT v.*, (SELECT count(*) FROM manuals WHERE vehicle_id = v.id AND status = 'ready') AS manuals, "
        "(SELECT count(*) FROM faults WHERE vehicle_id = v.id) AS faults FROM vehicles v ORDER BY v.type, make, model"
    )
    types = sorted({v["type"] for v in vehicles})
    chosen = request.args.get("type", "")
    if chosen in types:
        vehicles = [v for v in vehicles if v["type"] == chosen]
    return render_template("vehicles.html", vehicles=vehicles, types=types, chosen=chosen)


@blueprint.get("/vehicles/<int:vehicle_id>/image")
def image(vehicle_id):
    vehicle = vehicle_or_404(vehicle_id)
    if not vehicle["image"]:
        abort(404, "This vehicle has no picture.")
    response = send_from_directory(_library().images, vehicle["image"])
    response.headers["Cache-Control"] = "private, max-age=86400"  # the address changes with the picture
    return response


def _save(vehicle):
    """Create or update a vehicle from the form. Returns a response, or an error message."""
    values = {name: request.form.get(name, "").strip() for name in LIMITS}
    if any(not values[name] for name in ("make", "model", "type")):
        return "Enter the make, model and type."
    if long := next((name for name, limit in LIMITS.items() if len(values[name]) > limit), None):
        return f"Shorten the {long} to {LIMITS[long]} characters."
    upload = request.files.get("image")
    new_image = ""
    if upload and upload.filename:
        try:
            new_image = _library().save_image(upload.stream)
        except ValueError as error:
            return str(error)
    try:
        if vehicle is None:
            vehicle_id = _db().run(
                "INSERT INTO vehicles (make, model, type, notes, image) VALUES (?, ?, ?, ?, ?)",
                *values.values(),
                new_image,
            )
            flash("Vehicle added. Now upload its manuals.")
        else:
            vehicle_id = vehicle["id"]
            _db().run(
                "UPDATE vehicles SET make = ?, model = ?, type = ?, notes = ? WHERE id = ?",
                *values.values(),
                vehicle_id,
            )
            if new_image:  # hotspots belong to the old picture
                _db().run("UPDATE vehicles SET image = ?, hotspots = '[]' WHERE id = ?", new_image, vehicle_id)
                _library().remove_image(vehicle["image"])
            flash("Details saved.")
    except sqlite3.IntegrityError:
        _library().remove_image(new_image)
        return f"{values['make']} {values['model']} is already in the list."
    return redirect(url_for("vehicles.edit", vehicle_id=vehicle_id))


@blueprint.post("/vehicles/samples")
@requires("engineer")
def add_samples():
    added = _library().add_samples(current_app.extensions["settings"].seed_dir)
    if added:
        flash(f"{added} sample vehicles added. Their manuals are downloading and will be searchable in a few minutes.")
    else:
        flash("All the sample vehicles are already in the list.")
    return redirect(url_for("vehicles.index"))


@blueprint.get("/vehicles/new")
@requires("engineer")
def new():
    return render_template("vehicle_form.html", vehicle=None, values={}, types=TYPES)


@blueprint.post("/vehicles")
@requires("engineer")
def create():
    result = _save(None)
    if isinstance(result, str):
        page = render_template("vehicle_form.html", vehicle=None, values=request.form, types=TYPES, error=result)
        return page, 400
    return result


def _edit_page(vehicle, **extra):
    return render_template(
        "vehicle_form.html",
        vehicle=vehicle,
        types=TYPES,
        manuals=_db().all("SELECT * FROM manuals WHERE vehicle_id = ? ORDER BY title", vehicle["id"]),
        faults=_db().all("SELECT * FROM faults WHERE vehicle_id = ? ORDER BY system, part", vehicle["id"]),
        max_mb=current_app.extensions["settings"].max_upload_mb,
        **{"values": vehicle, "fault": {}, **extra},
    )


@blueprint.get("/vehicles/<int:vehicle_id>/edit")
@requires("engineer")
def edit(vehicle_id):
    return _edit_page(vehicle_or_404(vehicle_id))


@blueprint.post("/vehicles/<int:vehicle_id>/edit")
@requires("engineer")
def update(vehicle_id):
    vehicle = vehicle_or_404(vehicle_id)
    result = _save(vehicle)
    return (_edit_page(vehicle, values=request.form, error=result), 400) if isinstance(result, str) else result


@blueprint.post("/vehicles/<int:vehicle_id>/delete")
@requires("engineer")
def delete(vehicle_id):
    vehicle = vehicle_or_404(vehicle_id)
    _library().delete_vehicle(vehicle_id)
    flash(f"{vehicle['make']} {vehicle['model']} deleted.")
    return redirect(url_for("vehicles.index"))


@blueprint.post("/vehicles/<int:vehicle_id>/manuals")
@requires("engineer")
def add_manual(vehicle_id):
    vehicle = vehicle_or_404(vehicle_id)
    uploads = [u for u in request.files.getlist("file") if u.filename]
    title = request.form.get("title", "") if len(uploads) == 1 else ""  # several files keep their own names
    try:
        if not uploads:
            raise ValueError("Choose a manual to upload.")
        for upload in uploads:
            _library().check_manual(upload)
        for upload in uploads:
            _library().add_manual(vehicle_id, title, upload)
    except ValueError as error:
        return _edit_page(vehicle, manual_error=str(error)), 400
    what = "Manual uploaded. It" if len(uploads) == 1 else f"{len(uploads)} manuals uploaded. Each"
    flash(f"{what} can be searched as soon as indexing finishes.")
    return redirect(url_for("vehicles.edit", vehicle_id=vehicle_id, _anchor="manuals"))


@blueprint.post("/manuals/<int:manual_id>/delete")
@requires("engineer")
def delete_manual(manual_id):
    manual = _manual_or_404(manual_id)
    _library().delete_manual(manual_id)
    flash(f"{manual['title']} deleted.")
    return redirect(url_for("vehicles.edit", vehicle_id=manual["vehicle_id"], _anchor="manuals"))


@blueprint.get("/api/vehicles/<int:vehicle_id>/manuals")
@requires("engineer")
def manual_status(vehicle_id):
    vehicle_or_404(vehicle_id)
    rows = _db().all("SELECT id, status, progress, note FROM manuals WHERE vehicle_id = ?", vehicle_id)
    return jsonify([dict(r) for r in rows])


@blueprint.get("/manuals/<int:manual_id>")
def open_manual(manual_id):
    manual = _manual_or_404(manual_id)
    is_pdf = manual["file"].endswith(".pdf")
    response = send_from_directory(
        _library().files, manual["file"], mimetype="application/pdf" if is_pdf else "text/plain; charset=utf-8"
    )
    # The page policy would stop some browsers' built-in PDF viewers.
    response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
    return response


@blueprint.get("/manuals/<int:manual_id>/pages/<int:page>")
def manual_page(manual_id, page):
    """One page as a picture, so diagrams can be seen next to the answer."""
    manual = _manual_or_404(manual_id)
    picture = None
    if manual["status"] == "ready" and manual["file"].endswith(".pdf"):
        picture = render_page(_library().files / manual["file"], page)
    if picture is None:
        abort(404, "That page does not exist.")
    buffer = io.BytesIO()
    picture.save(buffer, "WEBP", quality=80)
    buffer.seek(0)
    response = send_file(buffer, mimetype="image/webp")
    response.headers["Cache-Control"] = "private, max-age=86400"
    return response


@blueprint.post("/vehicles/<int:vehicle_id>/faults")
@requires("engineer")
def add_fault(vehicle_id):
    vehicle = vehicle_or_404(vehicle_id)
    try:
        if any(len(value) > 500 for value in request.form.values()):
            raise ValueError("Keep each field under 500 characters.")
        _library().add_faults(vehicle_id, [request.form])
    except ValueError as error:
        return _edit_page(vehicle, fault=request.form, fault_error=str(error)), 400
    flash("Fault record added.")
    return redirect(url_for("vehicles.edit", vehicle_id=vehicle_id, _anchor="faults"))


@blueprint.post("/vehicles/<int:vehicle_id>/faults/<int:fault_id>/delete")
@requires("engineer")
def delete_fault(vehicle_id, fault_id):
    vehicle_or_404(vehicle_id)
    _library().delete_fault(vehicle_id, fault_id)
    flash("Fault record deleted.")
    return redirect(url_for("vehicles.edit", vehicle_id=vehicle_id, _anchor="faults"))
