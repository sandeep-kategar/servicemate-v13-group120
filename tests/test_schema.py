"""Tests for the output checks in schema.py (the 'grounding' improvement).

Each test gives the checker a model reply and a customer message, then checks which values survive.
A dropped value just becomes 'missing', so the bot asks the customer instead of guessing.
"""
from servicemate.schema import check_understanding


def check(name, slots, text, ground=True):
    """Run the checker on one intent and return the cleaned slots."""
    clean, errors = check_understanding({"intents": [{"name": name, "slots": slots}]}, text, ground)
    assert not errors
    return clean[0]["slots"]


def test_invented_date_and_slot_are_dropped():
    # PROVES: a date or slot the customer never said is removed (the "guessing" failure).
    assert check("book_clubhouse", {"date": "2026-12-07", "slot": "morning"}, "I want to book the clubhouse") == {}


def test_supported_values_are_kept():
    # PROVES: the check is not too strict. Values the customer did say survive.
    said = check("book_clubhouse", {"date": "2026-12-08", "slot": "evening"}, "book the clubhouse tomorrow evening")
    assert said == {"date": "2026-12-08", "slot": "evening"}


def test_slots_that_do_not_belong_to_the_intent_are_dropped():
    # PROVES: "category: general" on a booking cannot get through.
    assert check("book_clubhouse", {"date": "2026-12-20", "category": "general"}, "book the clubhouse on 2026-12-20") == {"date": "2026-12-20"}


def test_remembered_value_must_come_from_the_customer():
    assert check("remember", {"key": "pet", "value": "dog"}, "we have a cat") == {"key": "pet"}


def test_vague_complaint_is_asked_about_not_filed():
    # PROVES: "I have a complaint" has no problem in it, so description and category are dropped and the bot asks.
    assert check("raise_complaint", {"category": "other", "description": "I have a complaint"}, "I have a complaint") == {}


def test_real_complaint_is_kept():
    kept = check("raise_complaint", {"category": "lift", "description": "the lift is stuck"}, "the lift is stuck, please complain")
    assert kept["description"] == "the lift is stuck"


def test_grounding_can_be_switched_off_for_comparison():
    # PROVES: the experiment can compare with and without the improvement.
    assert check("book_clubhouse", {"date": "2026-12-07"}, "I want to book the clubhouse", ground=False) == {"date": "2026-12-07"}


def test_question_is_not_saved_as_a_fact():
    # PROVES: "what is our parking slot?" read as 'remember' by the model becomes a recall (found in the first real chat).
    clean, errors = check_understanding(
        {"intents": [{"name": "remember", "slots": {"key": "parking_slot", "value": "our parking slot"}}]},
        "what is our parking slot?")
    assert clean[0]["name"] == "recall" and clean[0]["slots"] == {}
