"""Turn one customer message into checked intents, with a recovery strategy.

If the model's output fails the checks, we show it the error and ask again,
up to 3 attempts. If every attempt fails we return None, and the caller must
tell the customer honestly instead of guessing.
"""
from datetime import date as _date
from pathlib import Path

from .schema import JSON_SCHEMA, extract_json, check_understanding


def understand(llm, text, today, prompt_file="prompts/system_v3.txt", fewshot_file=None,
               temperature=0.0, seed=42, ground=True, context=""):
    """Return a list of {"name", "slots"} intents, or None if the model never gave valid output.

    prompt_file:  the system prompt version to use
    fewshot_file: optional file of worked examples appended to the prompt (few-shot approach)
    temperature:  0 = most repeatable output; higher = more varied
    seed:         makes sampled output repeatable when temperature is above 0
    ground:       drop values the customer's words do not support (see schema.check_understanding)
    context:      optional background lines (saved facts, recent turns) placed before the message
    """
    system = Path(prompt_file).read_text(encoding="utf-8")
    if fewshot_file:                                        # few-shot = prompt + examples
        system += "\n\n" + Path(fewshot_file).read_text(encoding="utf-8")
    weekday = _date.fromisoformat(today).strftime("%A")
    user = f"TODAY: {today} ({weekday})\n" + (context + "\n" if context else "") + f"MESSAGE: {text}"
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    for attempt in range(3):
        res = llm.chat(messages, "understand", schema=JSON_SCHEMA, temperature=temperature, seed=seed)
        try:
            intents, errors = check_understanding(extract_json(res["text"]), text, ground)
        except ValueError as e:
            intents, errors = [], [f"invalid JSON: {e}"]
        if intents and not errors:
            return intents
        # recovery: show the model its own bad output and the reason it was rejected
        messages = messages[:2] + [
            {"role": "assistant", "content": res["text"]},
            {"role": "user", "content": f"Rejected: {errors}. Return only corrected JSON."}]
    return None
