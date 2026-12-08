"""Append-only log of every LLM call and tool call (one JSON object per line).

The assignment says report numbers must be traceable to this file, so we log
tokens, latency and model for every call. Never edit this file by hand.
Privacy redaction (keeping personal details out of the log) is added in the memory step.
"""
import json
import time
import uuid
from pathlib import Path


class Logger:
    def __init__(self, path="logs/run.jsonl", run="adhoc"):
        """path: log file. run: a label that groups records, e.g. 'final:prompt-v2'."""
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.run = run

    def log(self, kind, **data):
        """Write one record: id, timestamp, run label, kind ('llm', 'tool', ...) and the data."""
        record = {"id": uuid.uuid4().hex[:10], "ts": round(time.time(), 3),
                  "run": self.run, "kind": kind, **data}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")