"""The structured output format, plus code that checks the model's output.

The model's JSON is never trusted: we check its shape, then drop any detail
that does not appear in the customer's own words.
"""
import json
import re

INTENTS = ["check_availability", "book_clubhouse", "cancel_booking",
           "check_dues", "raise_complaint", "greeting", "out_of_scope"]
SLOT_KEYS = ["date", "slot", "booking_id", "category", "description"]
REQUIRED = {"check_availability": ["date"], "book_clubhouse": ["date", "slot"],
            "cancel_booking": ["booking_id"], "raise_complaint": ["category", "description"]}

# Passed to Ollama so decoding is forced into this shape.
JSON_SCHEMA = {
    "type": "object", "required": ["intents"],
    "properties": {"intents": {"type": "array", "items": {
        "type": "object", "required": ["name", "slots"],
        "properties": {"name": {"type": "string", "enum": INTENTS},
                       "slots": {"type": "object",
                                 "properties": {k: {"type": "string"} for k in SLOT_KEYS}}}}}}}


def extract_json(text):
    """Pull the first {...} block out of the text and parse it. Raises ValueError if none."""
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        raise ValueError("no JSON object found")
    return json.loads(m.group(0))


def check_understanding(obj, user_text):
    """Validate parsed output. Returns (clean_intents, errors).

    Format check:   'intents' is a non-empty list; each name is a known intent.
    Business check: a booking_id must literally appear in the customer's message,
                    otherwise the model invented it and the value is dropped.
    """
    errors, clean = [], []
    items = obj.get("intents") if isinstance(obj, dict) else None
    if not isinstance(items, list) or not items:
        return [], ["'intents' must be a non-empty list"]
    for it in items:
        if not isinstance(it, dict) or it.get("name") not in INTENTS:
            errors.append("unknown intent name")
            continue
        raw = it.get("slots") or {}
        slots = {k: str(v).strip() for k, v in raw.items()
                 if k in SLOT_KEYS and v not in (None, "")}
        if "booking_id" in slots:
            digits = re.sub(r"\D", "", slots["booking_id"])
            if digits and re.search(rf"\b{digits}\b", user_text):
                slots["booking_id"] = digits
            else:
                del slots["booking_id"]
        clean.append({"name": it["name"], "slots": slots})
    return clean, errors


def missing(intent):
    """Return the required slots this intent still lacks, so the bot can ask for them."""
    return [k for k in REQUIRED.get(intent["name"], []) if not intent["slots"].get(k)]