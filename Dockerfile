FROM python:3.12-slim-bookworm
WORKDIR /app
COPY requirements.txt .
COPY refresh_timer.py scheduler.py agent.py app.py signals.py sample.txt ./
COPY templates/ templates/
RUN --mount=type=secret,id=ca if [ -f /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca; fi; apt-get update && apt-get install -y --no-install-recommends chromium ca-certificates fonts-liberation && rm -rf /var/lib/apt/lists/* && \
    pip install --no-cache-dir -r requirements.txt && useradd -m scout && chown scout /app
RUN chown -R scout:scout /app
USER scout
EXPOSE 8000
CMD ["sh","-c","exec gunicorn -w 1 --threads 4 -b 0.0.0.0:${PORT:-8000} app:app"]
