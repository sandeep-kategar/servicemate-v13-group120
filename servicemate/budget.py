"""Token budget and short-term memory strategies.

Token counts here are ESTIMATES (characters / 4), used only to plan what fits.
The real token counts come from the model and are written to the log.
"""


def tokens(text):
    """Rough token estimate: about 4 characters per token."""
    return (len(text) + 3) // 4


def assemble(parts, budget, method="priority"):
    """Make the prompt parts fit inside the budget, cutting the least valuable lines first.

    parts:  {"memory": [lines, best first], "history": [lines, oldest first], "state": [lines]}
    method: "priority" cuts old history, then low-ranked memory; the state is NEVER cut.
            "naive" cuts lines from the top of the prompt whatever they are (the alternative we compare).
    Returns (trimmed parts, report), where the report says what was cut.
    """
    parts = {k: list(v) for k, v in parts.items()}
    total = lambda: sum(tokens("\n".join(v)) for v in parts.values())
    before, cut = total(), []
    if method == "priority":
        # (part, lines to keep, cut from the end?) in order of "cheapest to lose"
        for name, keep, from_end in (("history", 2, False), ("memory", 1, True),
                                     ("history", 0, False), ("memory", 0, True)):
            while total() > budget and len(parts.get(name, [])) > keep:
                parts[name].pop(-1 if from_end else 0)
                cut.append(name)
    else:
        for name in list(parts):
            while total() > budget and parts[name]:
                parts[name].pop(0)
                cut.append(name)
    report = {"before": before, "after": total(), "budget": budget,
              "parts": {k: tokens("\n".join(v)) for k, v in parts.items()},
              "cut": {n: cut.count(n) for n in set(cut)}}
    return parts, report


def short_term(history, strategy="summary", window=4):
    """Turn the conversation so far into prompt lines.

    history:  list of [user text, assistant text]
    strategy: "full"    keep every turn
              "window"  keep only the last `window` turns
              "summary" last `window` turns plus a one-line summary of what the customer asked earlier
    """
    recent = history if strategy == "full" else history[-window:]
    lines = [f"User: {u}\nAssistant: {a[:160]}" for u, a in recent]
    if strategy == "summary" and len(history) > window:
        older = "; ".join(u[:60] for u, _ in history[:-window])
        lines.insert(0, "Earlier the customer asked: " + older[-400:])
    return lines
