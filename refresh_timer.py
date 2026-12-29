"""Single-writer scheduling for the Render Postgres deployment."""

import json
import time
from datetime import UTC, datetime

INTERVAL = 600
LOCK_ID = 1516790554


def claim(db):
    # Session lock spans enrichment but holds no database transaction.
    if not db.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_ID,)).fetchone()[0]:
        return False
    db.execute(
        "CREATE TABLE IF NOT EXISTS scout_runs (started DOUBLE PRECISION PRIMARY KEY, details TEXT NOT NULL)"
    )
    return True


def latest(db):
    row = db.execute(
        "SELECT details FROM scout_runs ORDER BY started DESC LIMIT 1"
    ).fetchone()
    return json.loads(row[0]) if row else {}


def due(previous, now):
    return not previous or now - previous["started"] >= INTERVAL


def record(db, info):
    db.execute(
        "INSERT INTO scout_runs VALUES (%s,%s) ON CONFLICT(started) DO UPDATE SET details=excluded.details",
        (info["started"], json.dumps(info)),
    )
    db.execute("DELETE FROM scout_runs WHERE started < %s", (time.time() - 30 * 86400,))


def timestamp():
    return datetime.now(UTC).isoformat(timespec="seconds")
