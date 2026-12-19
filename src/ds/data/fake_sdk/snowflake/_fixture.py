"""State access for the fake SDK: the same files fake.py uses."""

import json
import os
from pathlib import Path

STATE = Path(os.environ["DS_FAKE"])


def config() -> dict:
    file = STATE / "config.json"
    data = json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}
    return {"ml_suffix": "X7Q9", "fail": [], "ml_sdk_version": "1.48.0", **data}


def event(kind: str, **data) -> None:
    with open(STATE / "events.jsonl", "a", encoding="utf-8") as handle:
        handle.write(json.dumps({"kind": kind, **data}, sort_keys=True, default=str) + "\n")


def put_object(fqn: str, kind: str, state: str) -> None:
    file = STATE / "snowflake.json"
    data = json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}
    data.setdefault("objects", {})[fqn] = {"type": kind, "state": state}
    temporary = file.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")
    os.replace(temporary, file)
