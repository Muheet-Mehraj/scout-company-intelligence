import hmac
import os
import threading
from contextlib import closing

from flask import Flask, abort, render_template, request, send_from_directory
from requests import HTTPError

from agent import Sheet, connect, records, run

app = Flask(__name__)
lock = threading.Lock()
state = {"status": "idle"}


def worker(recover=False):
    try:
        with closing(connect()) as db:
            stats = run(Sheet(), db, recover=True) if recover else run(Sheet(), db)
            state.update(status="finished", counts=stats)
    except Exception as e:
        state.update(status="failed", error=describe_failure(e))
    finally:
        lock.release()


@app.get("/")
def home():
    return render_template("index.html")


@app.get("/example")
def example():
    return send_from_directory(app.root_path, "sample.txt", mimetype="application/json")


@app.get("/health")
def health():
    return {"ok": True}


@app.before_request
def auth():
    if request.path.startswith("/api/"):
        token = os.getenv("RUN_TOKEN")
        if not token or not hmac.compare_digest(
            request.headers.get("Authorization", "").encode(),
            ("Bearer " + token).encode(),
        ):
            abort(401)


@app.post("/api/run")
def start():
    if not lock.acquire(False):
        return {"status": "running"}, 409
    state.clear()
    state.update(status="running")
    threading.Thread(target=worker, daemon=True).start()
    return {"status": "accepted"}, 202


@app.get("/api/status")
def status():
    return state.copy()


@app.get("/api/results")
def results():
    with closing(connect()) as db:
        return records(db)


def describe_failure(exc):
    if not isinstance(exc, HTTPError) or exc.response is None:
        return type(exc).__name__
    response = exc.response
    code = response.status_code
    hint = {
        400: "Check the Companies tab and range",
        401: "Check service account credentials",
        403: "Share the spreadsheet with the service account as Editor",
        404: "Check SHEET_ID and spreadsheet access",
        429: "Quota reached. Retry later",
    }.get(code, "Check Google Sheets availability")
    if code == 403 and (
        "SERVICE_DISABLED" in response.text or "accessNotConfigured" in response.text
    ):
        hint = "Enable Google Sheets API in the service account project"
    return f"Google Sheets HTTP {code} — {hint}"


def recover_pending():
    with closing(connect()) as db:
        return any(
            o["status"] == "Model retry" and not o.get("diagnosed")
            for o in records(db).values()
        )


if __name__ == "__main__":
    try:
        sheet = Sheet()
        print(
            "Sheets identity", sheet.api.credentials.service_account_email, flush=True
        )
        sheet.read("A1:B1")
        print("Sheets preflight OK", flush=True)
    except Exception as exc:
        print("Sheets preflight", describe_failure(exc), flush=True)


if __name__ == "app" and os.getenv("RENDER") and os.getenv("DATABASE_URL"):
    try:
        if recover_pending() and lock.acquire(False):
            state.update(status="running")
            threading.Thread(target=worker, args=(True,), daemon=True).start()
    except Exception as exc:
        print("Recovery skipped", type(exc).__name__, flush=True)
