"""Gunicorn settings. One worker keeps memory low and the rate limits accurate."""

import os

bind = f"0.0.0.0:{os.environ.get('PORT', '10000')}"
workers = 1
worker_class = "gthread"
threads = 16
timeout = 120
