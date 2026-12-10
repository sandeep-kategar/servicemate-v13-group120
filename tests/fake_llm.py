"""A keyword-rule stand-in for the language model, used ONLY to test our own code.

It lets the tests check the conversation manager, memory, state and safety rules without Ollama.
Its behaviour says NOTHING about how well a real language model understands customers.
"""
import json
import re
from datetime import date, timedelta


class FakeLLM:
    model = "fake-rules"

    def __init__(self):
        self.calls = 0

    def chat(self, messages, purpose, schema=None, **kw):
        self.calls += 1
        user = messages[-1]["content"]
        obj = self._react(user) if purpose == "react" else {"intents": self._understand(user)}
        text = json.dumps(obj)
        return {"text": text, "in": sum(len(m["content"]) for m in messages) // 4, "out": len(text) // 4, "latency_s": 0.0}

    def _react(self, user):
        goal = json.loads(re.search(r"GOAL: (.*)", user).group(1))
        if "check_availability ->" not in user:
            return {"thought": "look first", "action": "check_availability", "args": {"date": goal["date"]}}
        return {"thought": "book it", "action": "book_clubhouse", "args": goal}

    def _understand(self, user):
        msg = user.split("MESSAGE:")[-1].strip()
        today = re.search(r"TODAY: (\d{4}-\d\d-\d\d)", user).group(1)
        parts = re.split(r"\band also\b", msg, flags=re.I)
        found = [self._one(p.strip(), today) for p in parts]
        return found

    def _one(self, m, today):
        t = m.lower()
        s = {}
        d = re.search(r"\d{4}-\d\d-\d\d", t)
        if d:
            s["date"] = d.group(0)
        elif "tomorrow" in t:
            s["date"] = (date.fromisoformat(today) + timedelta(1)).isoformat()
        for x in ("morning", "afternoon", "evening"):
            if x in t:
                s["slot"] = x
        f = re.search(r"forget (?:about )?(?:my |our |the )?(.+?)[.!?]*$", t)
        if f:
            return {"name": "forget", "slots": {"target": f.group(1)}}
        if "remember about me" in t or "know about me" in t:
            return {"name": "recall", "slots": {}}
        r = re.search(r"\b(?:my|our) ([a-z ]+?) (?:is|are) (?:now )?(.+?)[.!?]*$", m, re.I)
        if r:
            return {"name": "remember", "slots": {"key": r.group(1).replace(" ", "_"), "value": r.group(2)}}
        if "cancel" in t:
            n = re.search(r"booking\s*#?\s*(\d+)", t)
            return {"name": "cancel_booking", "slots": {"booking_id": n.group(1)} if n else {}}
        if re.search(r"\b(dues|owe|maintenance)\b", t):
            return {"name": "check_dues", "slots": {}}
        if re.search(r"free|available", t):
            return {"name": "check_availability", "slots": s}
        if "book" in t:
            return {"name": "book_clubhouse", "slots": s}
        if re.search(r"complain|leak|stuck|broken|garbage", t):
            return {"name": "raise_complaint", "slots": {"description": m}}
        if re.match(r"(hi|hello|thanks)\b", t):
            return {"name": "greeting", "slots": {}}
        return {"name": "out_of_scope", "slots": {}}
