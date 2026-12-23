"""The chat page for one vehicle, and the API behind it."""

import json
import logging

from flask import Blueprint, Response, abort, current_app, g, jsonify, render_template, request

from ..config import Config
from ..knowledge import FAULT_FIELDS
from .vehicles import vehicle_or_404

log = logging.getLogger(__name__)
blueprint = Blueprint("assistant", __name__)

MAX_HISTORY_CHARS = 6000
MAX_MESSAGES = 21  # the longest history an admin can choose, plus the question


def parse_chat(data, config: Config) -> list[dict]:
    if not isinstance(data, dict) or not isinstance(data.get("messages"), list):
        abort(400, "Send a JSON object with a list of messages.")
    messages = []
    for item in data["messages"][-MAX_MESSAGES:]:
        if (
            not isinstance(item, dict)
            or item.get("role") not in ("user", "assistant")
            or not isinstance(item.get("content"), str)
        ):
            abort(400, "Each message needs a role and text content.")
        if content := item["content"].strip():
            messages.append({"role": item["role"], "content": content})
    if not messages or messages[-1]["role"] != "user":
        abort(400, "Enter a question first.")
    if len(messages[-1]["content"]) > config.max_message_chars:
        abort(400, f"Keep the question under {config.max_message_chars} characters.")
    for message in messages[:-1]:  # old turns are context only, so trimming beats rejecting
        message["content"] = message["content"][:MAX_HISTORY_CHARS]
    return messages


def vehicle_name(vehicle) -> str:
    return f"{vehicle['make']} {vehicle['model']} ({vehicle['type']})"


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@blueprint.get("/vehicles/<int:vehicle_id>")
def show(vehicle_id):
    vehicle = vehicle_or_404(vehicle_id)
    db, settings = current_app.extensions["db"], current_app.extensions["settings"]
    faults = db.all("SELECT * FROM faults WHERE vehicle_id = ? ORDER BY system, id", vehicle_id)
    manuals = db.all(
        "SELECT id, title, pages FROM manuals WHERE vehicle_id = ? AND status = 'ready' ORDER BY title", vehicle_id
    )
    page = {
        "vehicle": vehicle_id,
        "user": g.user["id"],
        "hotspots": json.loads(vehicle["hotspots"]) if vehicle["image"] else [],
        "faults": [{name: f[name] for name in FAULT_FIELDS} for f in faults],
        "manuals": [dict(m) for m in manuals],
    }
    return render_template(
        "chat.html",
        vehicle=vehicle,
        page=page,
        examples=list(dict.fromkeys(f["symptom"] for f in faults))[:: max(1, len(faults) // 3)][:3],
        manuals=manuals,
        max_chars=settings.max_message_chars,
    )


@blueprint.post("/api/vehicles/<int:vehicle_id>/chat")
def ask(vehicle_id):
    vehicle = vehicle_or_404(vehicle_id)
    services = current_app.extensions
    messages = parse_chat(request.get_json(), services["settings"])
    if wait := services["chat_limiter"].check(str(g.user["id"])):
        when = f"{wait} seconds" if wait <= 60 else "a few hours"
        response = jsonify(error=f"Question limit reached. Try again in {when}.")
        response.headers["Retry-After"] = str(wait)
        return response, 429
    chat, retriever, role = services["chat"], services["library"].retriever(vehicle_id), g.user["role"]
    name, notes = vehicle_name(vehicle), vehicle["notes"]

    def events():
        try:
            for event, data in chat.reply(retriever, name, notes, role, messages):
                yield sse(event, data)
        except Exception:
            log.exception("Chat failed")
            yield sse("error", {"message": "Something went wrong on the server. Try again."})

    return Response(events(), mimetype="text/event-stream", headers={"X-Accel-Buffering": "no"})
