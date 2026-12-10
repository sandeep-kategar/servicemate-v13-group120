"""The structured output format, plus code that checks the model's output.

The model's JSON is never trusted: we check its shape, then (with ground=True) drop any
detail that the customer's own words do not support.
"""
import json
import re

INTENTS = ["check_availability", "book_clubhouse", "cancel_booking", "check_dues", "raise_complaint",
           "remember", "recall", "forget", "greeting", "out_of_scope"]
SLOT_KEYS = ["date", "slot", "booking_id", "category", "description", "key", "value", "target"]
# Slots each intent may carry. Anything else is dropped (stops "category: general" on a booking).
INTENT_SLOTS = {"check_availability": ["date"], "book_clubhouse": ["date", "slot"],
                "cancel_booking": ["booking_id"], "raise_complaint": ["category", "description"],
                "remember": ["key", "value"], "forget": ["target"],
                "check_dues": [], "recall": [], "greeting": [], "out_of_scope": []}
REQUIRED = {"check_availability": ["date"], "book_clubhouse": ["date", "slot"],
            "cancel_booking": ["booking_id"], "raise_complaint": ["category", "description"],
            "remember": ["key", "value"], "forget": ["target"]}
# Words that only announce a complaint without describing any problem.
COMPLAINT_FILLER = {"i", "have", "a", "an", "complaint", "complain", "want", "to", "make", "raise", "file", "register",
                    "lodge", "log", "like", "would", "need", "there", "is", "problem", "issue", "my", "we", "wish",
                    "please", "about", "something", "some", "the", "it", "of"}
# A question ("what is our parking slot?") asks to be told something; it is never a request to save something.
QUESTION = re.compile(r"^\s*(what|which|where|who|do you|did you|can you tell|tell me|is there|show)\b|\?\s*$", re.I)
MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec"
# A date may only be kept if the customer wrote a date or a relative day word.
DATE_WORDS = re.compile(
    r"\d{4}-\d{2}-\d{2}|today|tomorrow|tonight|day after|next |this (?:mon|tue|wed|thu|fri|sat|sun)"
    r"|monday|tuesday|wednesday|thursday|friday|saturday|sunday|weekend"
    rf"|\d{{1,2}}(?:st|nd|rd|th)?\s*(?:of\s*)?(?:{MONTHS})|(?:{MONTHS})[a-z]*\s*\d{{1,2}}", re.I)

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


def check_understanding(obj, user_text, ground=True):
    """Validate parsed output. Returns (clean_intents, errors).

    Format check:    'intents' is a non-empty list; each name is a known intent.
    Business checks: a booking_id must literally appear in the customer's message.
    With ground=True (our own improvement) we also:
      - keep only the slots that belong to the intent,
      - keep a slot (morning/...) only if the customer said that word,
      - keep a date only if the customer wrote a date or a day word like 'tomorrow',
      - keep a remembered value only if it appears in the customer's words,
      - turn a question ("what is our parking slot?") that was read as 'remember' into 'recall',
      - drop a "complaint" description that only announces a complaint ("I have a complaint").
    A dropped value is simply 'missing', so the bot asks the customer instead of guessing.
    """
    errors, clean = [], []
    items = obj.get("intents") if isinstance(obj, dict) else None
    if not isinstance(items, list) or not items:
        return [], ["'intents' must be a non-empty list"]
    low = user_text.lower()
    for it in items:
        if not isinstance(it, dict) or it.get("name") not in INTENTS:
            errors.append("unknown intent name")
            continue
        raw = it.get("slots") or {}
        if not isinstance(raw, dict):
            errors.append("slots must be an object")
            continue
        slots = {k: str(v).strip() for k, v in raw.items()
                 if k in SLOT_KEYS and v not in (None, "") and str(v).strip().lower() not in ("null", "none", "unknown")}
        if "booking_id" in slots:
            digits = re.sub(r"\D", "", slots["booking_id"])
            if digits and re.search(rf"\b{digits}\b", user_text):
                slots["booking_id"] = digits
            else:
                del slots["booking_id"]
        if ground and it["name"] == "remember" and QUESTION.search(user_text):
            it = {"name": "recall", "slots": {}}             # a small model often mistakes "what is our X?" for "remember X"
            slots = {}
        if ground:
            slots = {k: v for k, v in slots.items() if k in INTENT_SLOTS[it["name"]]}
            if "slot" in slots:
                slots["slot"] = slots["slot"].lower()
                if slots["slot"] not in low:
                    del slots["slot"]
            if "date" in slots and not DATE_WORDS.search(user_text):
                del slots["date"]
            if "value" in slots and slots["value"].lower() not in low:
                del slots["value"]
            if it["name"] == "raise_complaint" and "description" in slots:
                rest = re.sub(r"[^a-z ]", " ", slots["description"].lower()).split()
                if all(w in COMPLAINT_FILLER for w in rest):      # "I have a complaint" says nothing about the problem
                    del slots["description"]
                    slots.pop("category", None)
        clean.append({"name": it["name"], "slots": slots})
    return clean, errors


def missing(intent):
    """Return the required slots this intent still lacks, so the bot can ask for them."""
    return [k for k in REQUIRED.get(intent["name"], []) if not intent["slots"].get(k)]
