"""Append-only log of every LLM call and tool call (one JSON object per line).

The assignment says report numbers must be traceable to this file, so we log
tokens, latency and model for every call. Never edit this file by hand.

Privacy: personal details are redacted BEFORE they are written.
  - names and remembered values are registered with add_secrets() and replaced by <redacted>
  - phone numbers and e-mail addresses are caught by patterns
  - the keys 'description' and 'value' are always redacted
During one conversation turn records are held in a buffer (begin/flush), so a value that is only
learned halfway through the turn is still redacted in the records written earlier in that turn.
"""
import json
import re
import time
import uuid
from pathlib import Path

REDACT_KEYS = {"description", "value"}


class Logger:
    def __init__(self, path="logs/run.jsonl", run="adhoc"):
        """path: log file. run: a label that groups records, e.g. 'final:main'."""
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.run = run
        self.secrets = set()
        self.buffer = None

    def add_secrets(self, *values):
        """Register strings that must never appear in the log (names, remembered values)."""
        self.secrets.update(str(v) for v in values if v and len(str(v)) >= 3)

    def redact(self, obj):
        """Return a copy of obj with personal details replaced by placeholders."""
        if isinstance(obj, dict):
            return {k: ("<redacted>" if k in REDACT_KEYS and isinstance(v, str) and v else self.redact(v))
                    for k, v in obj.items()}
        if isinstance(obj, list):
            return [self.redact(v) for v in obj]
        if isinstance(obj, str):
            for s in sorted(self.secrets, key=len, reverse=True):
                obj = re.sub(re.escape(s), "<redacted>", obj, flags=re.I)
            obj = re.sub(r"\b\d{10}\b", "<phone>", obj)
            obj = re.sub(r"[\w.+-]+@[\w-]+\.\w+", "<email>", obj)
        return obj

    def begin(self):
        """Start holding records until flush(), so redaction can use everything learned this turn."""
        self.buffer = []

    def flush(self):
        """Write the held records (redacted) and go back to writing immediately."""
        held, self.buffer = self.buffer or [], None
        for rec in held:
            self._write(rec)

    def _write(self, rec):
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(self.redact(rec), ensure_ascii=False) + "\n")

    def log(self, kind, **data):
        """Record one event: id, timestamp, run label, kind ('llm', 'tool', 'turn', ...) and the data."""
        rec = json.loads(json.dumps({"id": uuid.uuid4().hex[:10], "ts": round(time.time(), 3),
                                     "run": self.run, "kind": kind, **data}, default=str))
        if self.buffer is None:
            self._write(rec)
        else:
            self.buffer.append(rec)
        return rec
