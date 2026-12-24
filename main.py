"""Entry point: `gunicorn main:app` in production, `python main.py` for development."""

import os

from maintbot.web import create_app

app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)), threaded=True)
