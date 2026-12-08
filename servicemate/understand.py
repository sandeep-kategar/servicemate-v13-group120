"""Turn one customer message into checked intents, with a recovery strategy.

If the model's output fails the checks, we show it the error and ask again,
up to 3 attempts. If every attempt fails we return None, and the caller must
tell the customer honestly instead of guessing.
"""
from datetime import date as _date
from pathlib import Path

from .schema import JSON_SCHEMA, extract_json, check_understanding


def understand(llm, text, today, prompt_file="prompts/system_v1.txt"):
    """Return a list of {"name", "slots"} intents, or None if the model never gave valid output."""
    system = Path(prompt_file).read_text()
    weekday = _date.fromisoformat(today).strftime("%A")
    user = f"TODAY: {today} ({weekday})\nMESSAGE: {text}"
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    for attempt in range(3):
        res = llm.chat(messages, "understand", schema=JSON_SCHEMA)
        try:
            intents, errors = check_understanding(extract_json(res["text"]), text)
        except ValueError as e:
            intents, errors = [], [f"invalid JSON: {e}"]
        if intents and not errors:
            return intents
        # recovery: show the model its own bad output and the reason it was rejected
        messages = messages[:2] + [
            {"role": "assistant", "content": res["text"]},
            {"role": "user", "content": f"Rejected: {errors}. Return only corrected JSON."}]
    return None