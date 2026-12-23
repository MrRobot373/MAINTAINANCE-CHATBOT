FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN useradd --no-create-home app && mkdir /data && chown app /data
USER app
VOLUME /data

EXPOSE 10000
HEALTHCHECK CMD ["python", "-c", "import os, urllib.request as u; u.urlopen(f\"http://localhost:{os.environ.get('PORT', 10000)}/healthz\", timeout=3)"]
CMD ["gunicorn", "main:app"]
