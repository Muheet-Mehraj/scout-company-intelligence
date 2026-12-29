import hmac
import os
import threading
from contextlib import closing

from flask import Flask, abort, render_template, request, send_from_directory

from agent import Sheet, connect, records, run

app = Flask(__name__)
lock = threading.Lock()
state = {"status": "idle"}


def worker():
    try:
        with closing(connect()) as db:
            stats = run(Sheet(), db)
            state.update(status="finished", counts=stats)
    except Exception as e:
        state.update(status="failed", error=type(e).__name__)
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
