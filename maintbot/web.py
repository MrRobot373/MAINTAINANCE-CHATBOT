"""Flask application: sets everything up, guards every request, and handles errors."""

import logging
from datetime import timedelta

from flask import Flask, abort, flash, g, jsonify, redirect, render_template, request, url_for
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from . import auth
from .chat import ChatService
from .config import Config
from .db import Database
from .embedder import Embedder
from .library import Library
from .llm import ModelClient
from .ratelimit import RateLimiter
from .settings import AISettings, SettingsStore
from .views import accounts, admin, assistant, vehicles

log = logging.getLogger(__name__)

CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; "
    "connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)
# The front page shows visitors the landing page, and everyone else the vehicles.
PUBLIC = {"accounts.login", "vehicles.index", "health", "static"}
# Pages still open to someone who has to replace a temporary password.
BEFORE_PASSWORD_CHANGE = {"accounts.profile", "accounts.change_password", "accounts.logout"}
UPLOADS = {"vehicles.create", "vehicles.update", "vehicles.add_manual"}
SMALL_BODY = 256 * 1024


def create_app(config: Config | None = None, connect=None) -> Flask:
    """Build the app. `connect` can replace how AI settings become a model client, for tests."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    config = config or Config.from_env()
    config.data_dir.mkdir(parents=True, exist_ok=True)
    db = Database(config.data_dir / "maintbot.db")
    library = Library(db, Embedder(config.model_dir), config.data_dir)
    if db.is_new:
        library.seed(config.seed_dir)
    library.resume()
    if db.one("SELECT 1 FROM users") is None:
        if config.admin_username and config.admin_password:
            auth.create_user(
                db, config.admin_username, "Administrator", "admin", config.admin_password, must_change=False
            )
            log.info("Created the first admin account")
        else:
            log.warning("No accounts yet: set ADMIN_USERNAME and ADMIN_PASSWORD, then restart")
    secret_key = auth.load_secret_key(config.secret_key, config.data_dir)
    ai_settings = SettingsStore(db, config, secret_key)

    def connect_to_model(settings: AISettings) -> ModelClient | None:
        key = ai_settings.active_key()
        return ModelClient(config.base_url, key, settings.model, settings.think) if key else None

    if not ai_settings.active_key():
        log.warning("No API key: answers come straight from manuals and records until an admin adds one")
    log.info("Ready")

    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=secret_key,
        MAX_CONTENT_LENGTH=SMALL_BODY,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=config.cookie_secure,
        PERMANENT_SESSION_LIFETIME=timedelta(days=7),
    )
    if config.trusted_proxy_hops:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=config.trusted_proxy_hops, x_proto=1)
    app.extensions.update(
        settings=config,
        db=db,
        library=library,
        ai_settings=ai_settings,
        chat=ChatService(ai_settings, connect or connect_to_model),
        chat_limiter=RateLimiter(config.rate_limit_per_minute, config.rate_limit_per_day),
        login_limiter=RateLimiter(per_minute=5),
        address_limiter=RateLimiter(per_minute=30),
    )
    app.jinja_env.globals.update(csrf_token=auth.csrf_token, can=auth.can, ROLES=auth.ROLES)
    for blueprint in (accounts.blueprint, vehicles.blueprint, assistant.blueprint, admin.blueprint):
        app.register_blueprint(blueprint)

    def wants_json() -> bool:
        return request.path.startswith("/api/")

    @app.before_request
    def guard():
        """Everything needs an account unless it is listed in PUBLIC."""
        g.user = None
        if request.endpoint in ("static", "health"):
            return None
        g.user = auth.current_user(db)
        if g.user is None and request.endpoint not in PUBLIC:
            if wants_json():
                abort(401, "Your session has ended. Sign in again.")
            here = request.full_path.rstrip("?") if request.method == "GET" else None
            return redirect(url_for("accounts.login", next=here if here != "/" else None))
        if g.user and g.user["must_change_password"] and request.endpoint not in BEFORE_PASSWORD_CHANGE:
            if wants_json():
                abort(403, "Choose your own password first.")
            return redirect(url_for("accounts.profile"))
        if request.method == "POST":
            if request.endpoint in UPLOADS and auth.can("engineer"):
                request.max_content_length = config.max_upload_mb * 1024 * 1024
            sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token")
            if not auth.csrf_ok(sent):
                abort(400, "This page was open too long. Go back, reload it and try again.")
        return None

    @app.get("/healthz")
    def health():
        db.one("SELECT 1")
        return jsonify(status="ok")

    @app.errorhandler(HTTPException)
    def http_error(error):
        message = error.description
        if error.code == 413:
            message = f"That upload is too large. The limit is {config.max_upload_mb} MB."
        if wants_json():
            return jsonify(error=message), error.code
        g.setdefault("user", None)
        return render_template("error.html", code=error.code, message=message), error.code

    @app.errorhandler(auth.AccountError)
    def form_error(error):
        flash(str(error), "bad")
        return redirect(request.referrer if _same_site(request.referrer) else url_for("vehicles.index"))

    @app.after_request
    def secure(response):
        response.headers.setdefault("Content-Security-Policy", CSP)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        if request.endpoint != "static":
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    return app


def _same_site(url: str | None) -> bool:
    return bool(url) and url.startswith(request.host_url)
