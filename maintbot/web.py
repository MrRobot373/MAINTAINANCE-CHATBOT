"""Flask application: pages, chat API and health check."""

import json
import logging

from flask import Flask, Response, jsonify, render_template, request
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from .chat import ChatService
from .config import Config
from .embedder import Embedder
from .knowledge import load_knowledge
from .llm import create_client
from .ratelimit import RateLimiter
from .retrieval import Retriever

log = logging.getLogger(__name__)

# Inline styles are allowed only for Google's search-suggestion markup, which is
# shown in a sandboxed frame that cannot run scripts.
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "font-src 'self'; connect-src 'self'; frame-src 'self'; base-uri 'none'; form-action 'self'; "
    "frame-ancestors 'none'"
)
MAX_HISTORY_CHARS = 6000


class BadRequest(ValueError):
    """A problem with the request, worded for the person using the app."""


def parse_chat(data, config: Config) -> tuple[list[dict], bool]:
    if not isinstance(data, dict) or not isinstance(data.get("messages"), list):
        raise BadRequest("Send a JSON object with a list of messages.")
    messages = []
    for item in data["messages"][-config.max_history_turns :]:
        if (
            not isinstance(item, dict)
            or item.get("role") not in ("user", "assistant")
            or not isinstance(item.get("content"), str)
        ):
            raise BadRequest("Each message needs a role and text content.")
        if content := item["content"].strip():
            messages.append({"role": item["role"], "content": content})
    if not messages or messages[-1]["role"] != "user":
        raise BadRequest("Enter a question first.")
    if len(messages[-1]["content"]) > config.max_message_chars:
        raise BadRequest(f"Keep the question under {config.max_message_chars} characters.")
    while messages[0]["role"] != "user":  # models expect the user to speak first
        messages.pop(0)
    for message in messages[:-1]:  # old turns are context only, so trimming beats rejecting
        message["content"] = message["content"][:MAX_HISTORY_CHARS]
    return messages, data.get("web") is True


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def create_app(config: Config | None = None, llm="auto") -> Flask:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    config = config or Config.from_env()
    client = create_client(config) if llm == "auto" else llm
    documents = load_knowledge(config.knowledge_dir)
    retriever = Retriever(documents, Embedder(config.model_dir), config.cache_dir)
    chat = ChatService(retriever, client, config.top_k, config.web_search)
    limiter = RateLimiter(config.rate_limit_per_minute, config.rate_limit_per_day)
    log.info("Ready: %d documents, model=%s", len(documents), client.name if client else "none")
    if client is None:
        log.warning("No language model configured: answers come straight from the fault records")

    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 256 * 1024
    if config.trusted_proxy_hops:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=config.trusted_proxy_hops, x_proto=1)

    @app.get("/")
    def home():
        return render_template("index.html", max_chars=config.max_message_chars, web=chat.web_available)

    @app.get("/api/faults")
    def faults():
        return jsonify([d.fields for d in documents if d.kind == "fault"])

    @app.get("/healthz")
    def health():
        return jsonify(status="ok", documents=len(documents), model=client.name if client else None)

    @app.post("/api/chat")
    def ask():
        messages, web = parse_chat(request.get_json(), config)
        if wait := limiter.check(request.remote_addr or "unknown"):
            when = f"{wait} seconds" if wait <= 60 else "a few hours"
            response = jsonify(error=f"Too many questions at once. Try again in {when}.")
            response.headers["Retry-After"] = str(wait)
            return response, 429

        def events():
            try:
                for event, data in chat.reply(messages, web):
                    yield sse(event, data)
            except Exception:
                log.exception("Chat failed")
                yield sse("error", {"message": "Something went wrong on the server. Try again."})

        return Response(
            events(),
            mimetype="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @app.errorhandler(BadRequest)
    def bad_request(error):
        return jsonify(error=str(error)), 400

    @app.errorhandler(HTTPException)
    def http_error(error):
        return jsonify(error=error.description), error.code

    @app.after_request
    def secure(response):
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    return app
