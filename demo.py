"""Local replay with recorded inputs and verdict. No external credentials."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import app
from scout.agent import run, validate


class DemoSheet:
    def __init__(self):
        self.rows = [["PostHog", "posthog.com"]]

    def read(self):
        return self.rows

    def write(self, i, host, values):
        self.rows[i - 2][2:] = values


def replay(sheet, db):
    sample = json.loads(Path(__file__).with_name("examples").joinpath("sample.txt").read_text())
    return run(
        sheet,
        db,
        lambda host: sample["signals"],
        lambda data: validate(sample["verdict"], data),
    )


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        os.environ.pop("DATABASE_URL", None)
        os.environ.update(DB_FILE=tmp + "/demo.db", RUN_TOKEN="demo")
        sheet = DemoSheet()
        app.Sheet = lambda: sheet
        app.run = replay
        app.app.run(host="127.0.0.1", port=8080)
