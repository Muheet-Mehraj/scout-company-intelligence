import hmac
import os
import threading
import time
from contextlib import closing

from flask import Flask, abort, render_template, request, send_from_directory
from requests import HTTPError

from scout import refresh_timer as timer
from scout.agent import Sheet, connect, records, run
from scout.scheduler import authorized

app = Flask(__name__)
lock = threading.Lock()
state = {"status": "idle"}


def worker(source="dashboard"):
    global state
    persistent = bool(os.getenv("DATABASE_URL"))
    try:
        with closing(connect()) as db:
            if persistent:
                if not timer.claim(db):
                    if source != "timer":
                        state = {
                            "status": "failed",
                            "error": "Another worker is running",
                        }
                    return
                if source == "timer":
                    previous = timer.latest(db)
                    if not timer.due(previous, time.time()):
                        if previous and previous["status"] != "running":
                            state = previous
                        return
            info = {
                "status": "running",
                "source": source,
                "started": time.time(),
                "started_at": timer.timestamp(),
            }
            state = info
            if persistent:
                timer.record(db, info)
            try:
                stats = run(Sheet(), db)
                result = dict(info, status="finished", counts=stats)
            except Exception as exc:
                result = dict(info, status="failed", error=describe_failure(exc))
            result["finished_at"] = timer.timestamp()
            if persistent:
                timer.record(db, result)
            state = result
            print("Scout refresh", result, flush=True)
    except Exception as exc:
        state = {"status": "failed", "error": describe_failure(exc), "source": source}
        print("Refresh unavailable", type(exc).__name__, flush=True)
    finally:
        lock.release()


def timer_loop():
    time.sleep(20)
    while True:
        if lock.acquire(False):
            worker("timer")
        time.sleep(30)


@app.get("/")
def home():
    return render_template("index.html")


@app.get("/example")
def example():
    return send_from_directory(app.root_path, "examples/sample.txt", mimetype="application/json")


@app.get("/health")
def health():
    return {"ok": True}


@app.before_request
def auth():
    if request.path.startswith("/api/"):
        header = request.headers.get("Authorization", "")
        for name in ("RUN_TOKEN", "REVIEW_TOKEN"):
            token = os.getenv(name)
            if token and hmac.compare_digest(
                header.encode(), ("Bearer " + token).encode()
            ):
                return
        if (
            request.path in ("/api/status", "/api/run")
            and header.startswith("GitHub ")
            and authorized(header[7:])
        ):
            return
        abort(401)


@app.post("/api/run")
def start():
    if not lock.acquire(False):
        return {"status": "running"}, 409
    global state
    source = (
        "github"
        if request.headers.get("Authorization", "").startswith("GitHub ")
        else "dashboard"
    )
    state = {"status": "running", "source": source}
    threading.Thread(target=worker, args=(source,), daemon=True).start()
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

if (
    __name__ == "app"
    and os.getenv("RENDER") == "true"
    and os.getenv("DATABASE_URL")
    and os.getenv("SCOUT_TIMER", "on") == "on"
):
    threading.Thread(target=timer_loop, daemon=True, name="scout-timer").start()
