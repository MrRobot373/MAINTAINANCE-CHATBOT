"""What admins control from the site: API keys, the model, and what is sent to it."""

import base64
import hashlib
import json
from dataclasses import asdict, dataclass, fields

from cryptography.fernet import Fernet, InvalidToken

from .config import Config
from .db import Database

# How similar a source must be to the question. Tuned on evals/retrieval.json, where unrelated
# questions score at most 0.13 and related ones at least 0.29.
STRICTNESS = {"loose": 0.15, "normal": 0.22, "strict": 0.32}
MAX_INSTRUCTIONS = 4000
SOURCES = range(2, 13)
HISTORY = range(0, 21)


@dataclass(frozen=True)
class AISettings:
    model: str
    think: bool = False
    instructions: str = ""
    sources: int = 6
    strictness: str = "normal"
    history: int = 10

    @property
    def min_similarity(self) -> float:
        return STRICTNESS[self.strictness]


class SettingsStore:
    def __init__(self, db: Database, config: Config, secret_key: str):
        self._db = db
        self._config = config
        digest = hashlib.sha256(b"maintbot api keys\x00" + secret_key.encode()).digest()
        self._cipher = Fernet(base64.urlsafe_b64encode(digest))

    # Model and context

    def ai(self) -> AISettings:
        row = self._db.one("SELECT value FROM settings WHERE name = 'ai'")
        saved = json.loads(row["value"]) if row else {}
        known = {f.name for f in fields(AISettings)}
        return AISettings(**{"model": self._config.model, **{k: v for k, v in saved.items() if k in known}})

    def update_ai(self, **changes):
        settings = AISettings(**{**asdict(self.ai()), **changes})
        if not settings.model or len(settings.model) > 120:
            raise ValueError("Choose a model.")
        if len(settings.instructions) > MAX_INSTRUCTIONS:
            raise ValueError(f"Keep the workshop rules under {MAX_INSTRUCTIONS} characters.")
        if settings.sources not in SOURCES or settings.history not in HISTORY or settings.strictness not in STRICTNESS:
            raise ValueError("Choose one of the listed values.")
        self._db.run(
            "INSERT INTO settings (name, value) VALUES ('ai', ?) "
            "ON CONFLICT (name) DO UPDATE SET value = excluded.value",
            json.dumps(asdict(settings)),
        )

    # API keys: encrypted with the site's secret key, and never shown again after saving

    def api_keys(self) -> list:
        return self._db.all("SELECT id, label, hint, active, created_at FROM api_keys ORDER BY active DESC, label")

    def add_key(self, label: str, key: str):
        label, key = label.strip(), key.strip()
        if not label or len(label) > 60:
            raise ValueError("Enter a name of up to 60 characters for the key.")
        if not 16 <= len(key) <= 400 or not key.isascii() or not key.isprintable() or " " in key:
            raise ValueError("That does not look like an API key. Copy it again from NVIDIA, without spaces.")
        with self._db.connect() as db:
            db.execute("UPDATE api_keys SET active = 0")
            db.execute(
                "INSERT INTO api_keys (label, secret, hint, active) VALUES (?, ?, ?, 1)",
                (label, self._cipher.encrypt(key.encode()), key[-4:]),
            )

    def use_key(self, key_id: int):
        with self._db.connect() as db:
            db.execute("UPDATE api_keys SET active = 0")
            db.execute("UPDATE api_keys SET active = 1 WHERE id = ?", (key_id,))

    def delete_key(self, key_id: int):
        self._db.run("DELETE FROM api_keys WHERE id = ?", key_id)

    def active_key(self) -> str:
        """The key in use: the one chosen on the site, else the server's NVIDIA_API_KEY."""
        row = self._db.one("SELECT secret FROM api_keys WHERE active")
        if row is None:
            return self._config.api_key
        try:
            return self._cipher.decrypt(row["secret"]).decode()
        except InvalidToken:
            return ""  # SECRET_KEY changed since it was saved

    # Usage

    def record_question(self, problem: str = ""):
        self._db.run(
            "INSERT INTO usage (day, questions, failed) VALUES (date('now'), 1, ?) ON CONFLICT (day) DO UPDATE "
            "SET questions = questions + 1, failed = failed + excluded.failed",
            bool(problem),
        )
        if problem:
            self._db.run(
                "INSERT INTO settings (name, value) VALUES ('problem', ?) "
                "ON CONFLICT (name) DO UPDATE SET value = excluded.value",
                problem,
            )

    def usage(self) -> dict:
        row = self._db.one(
            "SELECT total(questions) AS questions, total(failed) AS failed, "
            "total(CASE WHEN day = date('now') THEN questions END) AS today, "
            "total(CASE WHEN day = date('now') THEN failed END) AS failed_today "
            "FROM usage WHERE day > date('now', '-30 days')"
        )
        problem = self._db.one("SELECT value FROM settings WHERE name = 'problem'")
        return {**{k: int(row[k]) for k in row.keys()}, "problem": problem["value"] if problem else ""}  # noqa: SIM118
