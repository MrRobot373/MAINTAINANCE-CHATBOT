"""Accounts, roles, sessions and request-forgery protection."""

import hmac
import os
import re
import secrets
import sqlite3
from functools import wraps
from pathlib import Path

from flask import abort, g, session
from werkzeug.security import check_password_hash, generate_password_hash

from .db import Database

# Each role can do everything the ones before it can.
ROLES = {
    "worker": "Asks questions and gets operator-level checks",
    "technician": "Gets full repair steps",
    "engineer": "Also manages vehicles, manuals and fault records",
    "admin": "Also manages accounts",
}
RANK = {role: n for n, role in enumerate(ROLES)}
MIN_PASSWORD = 10

_NOBODY = generate_password_hash(secrets.token_hex(16))


class AccountError(ValueError):
    """A problem worded for the person filling in the form."""


def load_secret_key(configured: str, data_dir: Path) -> str:
    if configured:
        return configured
    path = data_dir / "secret_key"
    if not path.exists():
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
            file.write(secrets.token_hex(32))
    return path.read_text()


def check_new_password(password: str, username: str):
    if len(password) < MIN_PASSWORD:
        raise AccountError(f"Use a password of at least {MIN_PASSWORD} characters.")
    if len(password) > 200:
        raise AccountError("Use a password of at most 200 characters.")
    if password.lower() == username.lower():
        raise AccountError("The password cannot be the username.")


def create_user(db: Database, username: str, name: str, role: str, password: str, phone="", must_change=True) -> int:
    username, name = username.strip(), name.strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]{3,40}", username):
        raise AccountError("Use 3 to 40 letters, numbers, dots, dashes or underscores for the username.")
    if not name or len(name) > 80:
        raise AccountError("Enter a name of up to 80 characters.")
    if role not in ROLES:
        raise AccountError("Choose a role.")
    check_new_password(password, username)
    try:
        return db.run(
            "INSERT INTO users (username, name, phone, role, password_hash, must_change_password) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            username,
            name,
            phone.strip()[:30],
            role,
            generate_password_hash(password),
            must_change,
        )
    except sqlite3.IntegrityError:
        raise AccountError(f"The username {username} is already taken.") from None


def set_password(db: Database, user_id: int, password: str, must_change: bool):
    """Change a password and sign the user out everywhere."""
    user = db.one("SELECT username FROM users WHERE id = ?", user_id)
    check_new_password(password, user["username"])
    db.run(
        "UPDATE users SET password_hash = ?, must_change_password = ?, session_version = session_version + 1 "
        "WHERE id = ?",
        generate_password_hash(password),
        must_change,
        user_id,
    )


def update_access(db: Database, user_id: int, role: str, active: bool):
    if role not in ROLES:
        raise AccountError("Choose a role.")
    with db.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            "UPDATE users SET role = ?, active = ?, session_version = session_version + (active != ?) WHERE id = ?",
            (role, active, active, user_id),
        )
        admins = "SELECT count(*) FROM users WHERE role = 'admin' AND active"
        if not connection.execute(admins).fetchone()[0]:
            raise AccountError("Keep at least one active admin.")


def verify(db: Database, username: str, password: str) -> sqlite3.Row | None:
    user = db.one("SELECT * FROM users WHERE username = ?", username.strip())
    # Always check a hash, so response time does not reveal which usernames exist.
    correct = check_password_hash(user["password_hash"] if user else _NOBODY, password[:200])
    return user if user and correct and user["active"] else None


def sign_in(user: sqlite3.Row):
    session.clear()
    session.permanent = True
    session.update(user=user["id"], version=user["session_version"])


def current_user(db: Database) -> sqlite3.Row | None:
    if "user" not in session:
        return None
    user = db.one("SELECT * FROM users WHERE id = ? AND active", session["user"])
    if user is None or user["session_version"] != session.get("version"):
        session.clear()
        return None
    return user


def can(role: str) -> bool:
    """True when the signed-in user has this role or a higher one."""
    return g.user is not None and RANK[g.user["role"]] >= RANK[role]


def requires(role: str):
    def decorate(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not can(role):
                abort(403, f"This needs the {role} role. Ask an admin if you should have it.")
            return view(*args, **kwargs)

        return wrapped

    return decorate


def csrf_token() -> str:
    return session.setdefault("csrf", secrets.token_hex(16))


def csrf_ok(sent: str | None) -> bool:
    return bool(sent) and hmac.compare_digest(sent.encode(), session.get("csrf", "").encode())
