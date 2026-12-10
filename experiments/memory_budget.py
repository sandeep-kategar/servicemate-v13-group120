"""Measure three memory/budget design choices on fixed synthetic data (no language model needed, repeatable).

    python -m experiments.memory_budget

A. Long-term memory retrieval: our hybrid ranking vs the simple 'newest first' alternative.
B. Token budget: our priority cutting vs the naive 'cut from the top' alternative, at shrinking budgets.
C. Short-term memory: full history vs last-4 window vs window + summary line.
Results are printed and saved to results/memory_budget.json (used by the report).
"""
import json
import sqlite3
from pathlib import Path

from servicemate.budget import assemble, short_term, tokens
from servicemate.db import connect
from servicemate.memory import Memory

# (key, value, date saved, kind) - what Asha's household has told the desk over three months
FACTS = [("parking_slot", "P-17", "2026-09-10", "preference"), ("pet", "a small dog", "2026-09-20", "preference"),
         ("preferred_slot", "evening", "2026-10-02", "preference"), ("vehicle", "blue scooter", "2026-11-15", "preference"),
         ("gate_instruction", "call before delivery", "2026-11-22", "preference"),
         ("alternate_address", "tower B office", "2026-11-28", "preference"),
         ("food_preference", "vegetarian catering", "2026-11-30", "preference"),
         ("past_request", "booked clubhouse 2026-11-29 morning", "2026-11-29", "episode"),
         ("past_request", "complained about the lift 2026-12-01", "2026-12-01", "episode"),
         ("past_request", "asked about dues 2026-12-03", "2026-12-03", "episode")]
# (question, the key that should come first)
QUERIES = [("which parking slot do we have", "parking_slot"), ("do we have a pet dog", "pet"),
           ("what slot do I prefer for the clubhouse", "preferred_slot"), ("what vehicle do we own", "vehicle"),
           ("how should the gate guard handle a delivery", "gate_instruction"),
           ("what is our alternate address", "alternate_address"), ("what food do I like", "food_preference")]


def retrieval():
    """A. For each question, is the right fact ranked first / in the top 3?"""
    con = connect(":memory:")
    for key, value, day, kind in FACTS:
        Memory(con, "A101", "M1", day).save(key, value, kind)
    mem = Memory(con, "A101", "M1", "2026-12-07")
    out = {}
    for method in ("recency", "hybrid"):
        top1 = top3 = 0
        for q, want in QUERIES:
            ranked = [f["key"] for f in mem.retrieve(q, k=3, method=method)]
            top1 += ranked[:1] == [want]
            top3 += want in ranked
        out[method] = {"top1": top1, "top3": top3, "queries": len(QUERIES)}
    return out


def budget():
    """B. Shrink the budget; check what survives. 'state' must never be lost; the best memory line should survive."""
    memory = [f"{k.replace('_', ' ')}: {v}" for k, v, _, _ in FACTS]               # best first (as the ranker would give)
    history = [f"User: message number {i} about the clubhouse booking and dues\nAssistant: reply {i}" for i in range(8)]
    state = ["WAITING FOR: details of book_clubhouse (date missing)", "PENDING: none"]
    rows = []
    for limit in (400, 250, 150, 100, 60):
        row = {"budget": limit}
        for method in ("priority", "naive"):
            kept, rep = assemble({"memory": memory, "history": history, "state": state}, limit, method)
            row[method] = {"tokens_after": rep["after"], "state_kept": len(kept["state"]) == len(state),
                           "best_memory_kept": memory[0] in kept["memory"], "memory_lines": len(kept["memory"]),
                           "history_lines": len(kept["history"])}
        rows.append(row)
    return rows


def short_term_strategies():
    """C. A 12-turn chat; the customer's first request mentions date 2026-12-20. Do we still know it, and at what size?"""
    history = [["I want the clubhouse on 2026-12-20", "Which slot?"]] + \
              [[f"question {i} about dues", f"answer {i}"] for i in range(11)]
    rows = {}
    for strategy in ("full", "window", "summary"):
        text = "\n".join(short_term(history, strategy, 4))
        rows[strategy] = {"tokens": tokens(text), "remembers_first_request": "2026-12-20" in text}
    return rows


if __name__ == "__main__":
    result = {"retrieval": retrieval(), "budget": budget(), "short_term": short_term_strategies()}
    print(json.dumps(result, indent=1))
    Path("results").mkdir(exist_ok=True)
    json.dump(result, open("results/memory_budget.json", "w"), indent=1)
