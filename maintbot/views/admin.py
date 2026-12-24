"""Admin pages for the AI: API keys and model, and the context sent with each question."""

import time

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for

from ..auth import ROLES, requires
from ..llm import LLMError, ModelClient, list_models
from ..settings import HISTORY, MAX_INSTRUCTIONS, SOURCES
from .assistant import vehicle_name
from .vehicles import vehicle_or_404

blueprint = Blueprint("admin", __name__, url_prefix="/admin")

MODELS_FOR = 3600  # seconds to remember the list of models
_models: dict[str, tuple[float, list[str]]] = {}


def _settings():
    return current_app.extensions["ai_settings"]


def _config():
    return current_app.extensions["settings"]


def _available_models() -> list[str]:
    url = _config().base_url
    fetched, models = _models.get(url, (0, []))
    if not models or time.monotonic() - fetched > MODELS_FOR:
        models = list_models(url, _settings().active_key())
        _models[url] = (time.monotonic(), models)
    return models


@blueprint.get("/keys")
@requires("admin")
def keys():
    store = _settings()
    return render_template(
        "keys.html",
        keys=store.api_keys(),
        server_key=bool(_config().api_key),
        readable=bool(store.active_key()),
        ai=store.ai(),
        models=_available_models(),
        usage=store.usage(),
    )


def _back_to_keys(message: str, category: str = "message"):
    flash(message, category)
    return redirect(url_for("admin.keys"))


@blueprint.post("/keys")
@requires("admin")
def add_key():
    try:
        _settings().add_key(request.form.get("label", ""), request.form.get("key", ""))
    except ValueError as error:
        return _back_to_keys(str(error), "bad")
    return _back_to_keys("Key saved and in use. Test it below.")


def _key_or_404(key_id: int):
    found = next((k for k in _settings().api_keys() if k["id"] == key_id), None)
    return found or abort(404, "That key does not exist.")


@blueprint.post("/keys/<int:key_id>/use")
@requires("admin")
def use_key(key_id):
    key = _key_or_404(key_id)
    _settings().use_key(key_id)
    return _back_to_keys(f"{key['label']} is now in use.")


@blueprint.post("/keys/<int:key_id>/delete")
@requires("admin")
def delete_key(key_id):
    key = _key_or_404(key_id)
    _settings().delete_key(key_id)
    return _back_to_keys(f"{key['label']} deleted here. Revoke it at NVIDIA too if it is no longer needed.")


@blueprint.post("/model")
@requires("admin")
def model():
    try:
        _settings().update_ai(model=request.form.get("model", "").strip(), think="think" in request.form)
    except ValueError as error:
        return _back_to_keys(str(error), "bad")
    return _back_to_keys("Model saved. Test it below.")


@blueprint.post("/test")
@requires("admin")
def test():
    ai, key = _settings().ai(), _settings().active_key()
    if not key:
        return _back_to_keys("Add an API key first.", "bad")
    started = time.monotonic()
    try:
        client = ModelClient(_config().base_url, key, ai.model, ai.think)
        answer = "".join(
            client.stream("Answer in one short sentence.", [{"role": "user", "content": "Are you ready?"}])
        )
    except LLMError as error:
        return _back_to_keys(f"The test failed. {error.advice}", "bad")
    if not answer.strip():
        return _back_to_keys("The test failed. The model sent an empty answer. Choose another model.", "bad")
    return _back_to_keys(f"It works. {ai.model} answered in {time.monotonic() - started:.1f} seconds.")


def _context_page(**extra):
    vehicles = current_app.extensions["db"].all("SELECT id, make, model FROM vehicles ORDER BY make, model")
    return render_template(
        "context.html",
        **{
            "ai": _settings().ai(),
            "vehicles": [(v["id"], f"{v['make']} {v['model']}") for v in vehicles],
            "roles": [(role, role.capitalize()) for role in ROLES],
            "sources": [(n, n) for n in SOURCES],
            "history": [(n, n or "None") for n in HISTORY],
            "max_instructions": MAX_INSTRUCTIONS,
            "tried": {},
            **extra,
        },
    )


@blueprint.get("/context")
@requires("admin")
def context():
    return _context_page()


@blueprint.post("/context")
@requires("admin")
def save_context():
    form = request.form
    try:
        _settings().update_ai(
            instructions=form.get("instructions", "").replace("\r\n", "\n").strip(),
            sources=int(form.get("sources", "")),
            strictness=form.get("strictness", ""),
            history=int(form.get("history", "")),
        )
    except ValueError as error:
        # int() has its own wording, which is not meant for people
        flash(str(error) if "int()" not in str(error) else "Choose one of the listed values.", "bad")
    else:
        flash("Context saved. It applies from the next question.")
    return redirect(url_for("admin.context"))


@blueprint.post("/context/preview")
@requires("admin")
def preview():
    form = request.form
    question = form.get("question", "").strip()[: _config().max_message_chars]
    vehicle_id, role = form.get("vehicle", type=int), form.get("role")
    if not question or vehicle_id is None or role not in ROLES:
        flash("Choose a vehicle and role, and enter a question.", "bad")
        return redirect(url_for("admin.context"))
    vehicle, services = vehicle_or_404(vehicle_id), current_app.extensions
    hits, prompt = services["chat"].preview(
        services["library"].retriever(vehicle_id), vehicle_name(vehicle), vehicle["notes"], role, question
    )
    return _context_page(tried=form, hits=hits, prompt=prompt, tokens=len(prompt) // 4)
