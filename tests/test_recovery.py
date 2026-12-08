"""Recovery tests: what understand() does when the model's output is bad.

A scripted fake model replaces the real one, so these tests are fast and exact.
They test the retry MECHANISM (re-ask, then give up honestly). They do not
measure how well a real model repairs its own output.
"""
import json

import pytest

from servicemate.understand import understand

# a correct model reply, used as the "second attempt" in most tests
GOOD = json.dumps({"intents": [{"name": "check_dues", "slots": {}}]})
TODAY = "2026-12-07"


class ScriptedLLM:
    """Fake model: returns the given replies one per call, repeating the last one."""

    def __init__(self, replies):
        self.replies = replies
        self.calls = 0          # how many times the model was called
        self.seen = []          # the messages sent on each call

    def chat(self, messages, purpose, schema=None, temperature=0.0, seed=42, **kw):
        self.seen.append(messages)
        text = self.replies[min(self.calls, len(self.replies) - 1)]
        self.calls += 1
        return {"text": text, "in": 0, "out": 0, "latency_s": 0}


# four kinds of broken output the real model could produce
BAD_OUTPUTS = {
    "not json": "Sure, I can help with that!",
    "unknown intent": '{"intents":[{"name":"book_everything","slots":{}}]}',
    "empty list": '{"intents":[]}',
    "truncated": '{"intents":[{"name":"check_du',
    "wrong shape": '{"result":"ok"}',
}


@pytest.mark.parametrize("bad", list(BAD_OUTPUTS.values()), ids=list(BAD_OUTPUTS))
def test_bad_output_is_repaired_on_second_attempt(bad):
    # PROVES: each kind of broken output triggers a re-ask, and a good second reply is accepted.
    # GIVEN the model first returns broken output, THEN a valid reply,
    # WHEN we call understand(), THEN we get the intent and exactly 2 model calls were used.
    llm = ScriptedLLM([bad, GOOD])
    result = understand(llm, "how much do we owe?", TODAY)
    assert result[0]["name"] == "check_dues" and llm.calls == 2


def test_gives_up_after_three_attempts():
    # PROVES: no endless loop and no guessing. After 3 bad replies we return None,
    # so the caller can tell the customer honestly that we did not understand.
    llm = ScriptedLLM(["still not json"])
    assert understand(llm, "how much do we owe?", TODAY) is None and llm.calls == 3


def test_retry_shows_the_model_why_it_was_rejected():
    # PROVES: the recovery strategy is "show the model its error", not a blind retry.
    # WHEN the first reply is rejected, THEN the second call's last message says "Rejected".
    llm = ScriptedLLM([BAD_OUTPUTS["unknown intent"], GOOD])
    understand(llm, "how much do we owe?", TODAY)
    assert "Rejected" in llm.seen[1][-1]["content"]


def test_invented_booking_id_is_dropped():
    # PROVES: the business check removes a value the customer never said.
    # GIVEN the model invents booking_id 7, WHEN the message has no number,
    # THEN the id is dropped, so the bot will ask "which booking?" and cancel nothing.
    invented = '{"intents":[{"name":"cancel_booking","slots":{"booking_id":"7"}}]}'
    result = understand(ScriptedLLM([invented]), "cancel my booking", TODAY)
    assert result[0]["slots"] == {}


def test_real_booking_id_is_kept():
    # PROVES: the check is not too strict. A number the customer really wrote survives.
    said = '{"intents":[{"name":"cancel_booking","slots":{"booking_id":"7"}}]}'
    result = understand(ScriptedLLM([said]), "cancel booking 7", TODAY)
    assert result[0]["slots"] == {"booking_id": "7"}