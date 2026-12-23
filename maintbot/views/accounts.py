"""Signing in, the user's own profile, and account management for admins."""

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, session, url_for

from .. import auth

blueprint = Blueprint("accounts", __name__)


def _db():
    return current_app.extensions["db"]


def _safe_next(target: str | None) -> str:
    """Only follow links back into this site."""
    if target and target.startswith("/") and not target.startswith(("//", "/\\")) and target.isprintable():
        return target
    return url_for("vehicles.index")


@blueprint.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(url_for("vehicles.index"))
    if request.method == "GET":
        return render_template("login.html", ready=_db().one("SELECT 1 FROM users") is not None)
    username, password = request.form.get("username", ""), request.form.get("password", "")
    limits = current_app.extensions
    address = request.remote_addr or "unknown"
    wait = limits["address_limiter"].check(address) or limits["login_limiter"].check(
        f"{address} {username.strip().lower()[:40]}"
    )
    if wait:
        message, status = f"Too many attempts. Try again in {wait} seconds.", 429
    elif user := auth.verify(_db(), username, password):
        auth.sign_in(user)
        return redirect(_safe_next(request.args.get("next")))
    else:
        message, status = "That username and password do not match an active account.", 401
    return render_template("login.html", ready=True, error=message, username=username), status


@blueprint.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("accounts.login"))


@blueprint.route("/profile", methods=["GET", "POST"])
def profile():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        if not name or len(name) > 80:
            raise auth.AccountError("Enter a name of up to 80 characters.")
        phone = request.form.get("phone", "").strip()[:30]
        _db().run("UPDATE users SET name = ?, phone = ? WHERE id = ?", name, phone, g.user["id"])
        flash("Profile saved.")
        return redirect(url_for("accounts.profile"))
    return render_template("profile.html")


@blueprint.post("/profile/password")
def change_password():
    form = request.form
    if wait := current_app.extensions["login_limiter"].check(f"change {g.user['id']}"):
        raise auth.AccountError(f"Too many attempts. Try again in {wait} seconds.")
    if not auth.verify(_db(), g.user["username"], form.get("current", "")):
        raise auth.AccountError("The current password is not right.")
    new = form.get("new", "")
    if new != form.get("repeat", ""):
        raise auth.AccountError("The two new passwords do not match.")
    if new == form.get("current"):
        raise auth.AccountError("Choose a password different from the current one.")
    auth.set_password(_db(), g.user["id"], new, must_change=False)
    auth.sign_in(_db().one("SELECT * FROM users WHERE id = ?", g.user["id"]))
    flash("Password changed.")
    return redirect(url_for("vehicles.index" if g.user["must_change_password"] else "accounts.profile"))


@blueprint.get("/users")
@auth.requires("admin")
def users():
    return render_template("users.html", users=_db().all("SELECT * FROM users ORDER BY active DESC, name"))


@blueprint.post("/users")
@auth.requires("admin")
def create_user():
    form = request.form
    auth.create_user(
        _db(),
        form.get("username", ""),
        form.get("name", ""),
        form.get("role", ""),
        form.get("password", ""),
        form.get("phone", ""),
    )
    flash(f"Account created for {form['name'].strip()}. They choose their own password when they first sign in.")
    return redirect(url_for("accounts.users"))


def _user_or_404(user_id: int):
    return _db().one("SELECT * FROM users WHERE id = ?", user_id) or abort(404, "That account does not exist.")


@blueprint.post("/users/<int:user_id>/access")
@auth.requires("admin")
def update_access(user_id):
    user = _user_or_404(user_id)
    auth.update_access(_db(), user_id, request.form.get("role", ""), "active" in request.form)
    flash(f"Access updated for {user['name']}.")
    return redirect(url_for("accounts.users"))


@blueprint.post("/users/<int:user_id>/password")
@auth.requires("admin")
def reset_password(user_id):
    user = _user_or_404(user_id)
    if user_id == g.user["id"]:
        raise auth.AccountError("Change your own password on your profile page.")
    auth.set_password(_db(), user_id, request.form.get("password", ""), must_change=True)
    flash(f"Temporary password set for {user['name']}. They have been signed out.")
    return redirect(url_for("accounts.users"))
