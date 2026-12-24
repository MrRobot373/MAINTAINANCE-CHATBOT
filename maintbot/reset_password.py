"""Get back in when no admin can sign in: python -m maintbot.reset_password USERNAME

Run it on the server, with the same DATA_DIR as the app. It prints a temporary password.
"""

import secrets
import sys

from . import auth
from .config import Config
from .db import Database


def main(arguments: list[str]) -> int:
    if len(arguments) != 1:
        print(__doc__)
        return 2
    path = Config.from_env().data_dir / "maintbot.db"
    if not path.exists():
        print(f"No database at {path}. Set DATA_DIR to the folder the app uses.")
        return 1
    db = Database(path)
    user = db.one("SELECT id, username FROM users WHERE username = ?", arguments[0])
    if user is None:
        print(f"There is no account called {arguments[0]}.")
        return 1
    password = secrets.token_urlsafe(12)
    auth.set_password(db, user["id"], password, must_change=True)
    db.run("UPDATE users SET active = 1 WHERE id = ?", user["id"])
    print(f"Temporary password for {user['username']}: {password}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
