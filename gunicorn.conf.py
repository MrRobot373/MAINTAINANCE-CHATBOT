"""Gunicorn settings. One worker keeps memory low and the rate limits accurate."""

import os

bind = f"0.0.0.0:{os.environ.get('PORT', '10000')}"
workers = 1
worker_class = "gthread"
# Each answer being written holds a thread, mostly waiting for the AI, so allow many.
threads = 100
timeout = 120
