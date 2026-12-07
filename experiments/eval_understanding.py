"""Score one prompt version on the fixed understanding test set.

Usage:  python -m experiments.eval_understanding --prompt prompts/system_v1.txt --label v1

Metrics (each one maps to a real failure):
  intent_exact - the set of intent names matches the gold answer exactly.
                 A missed or extra intent means a wrong or missing action.
  slot_acc     - share of gold slot values the model got right
                 (a wrong date would book the wrong day).
  tokens       - prompt + output tokens, i.e. the cost of this prompt version.
Every model call is also written to the log, tagged with --label.
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

from servicemate.llm import OllamaLLM
from servicemate.logger import Logger
from servicemate.understand import understand

TODAY = "2026-12-07"   # fixed session date, so "tomorrow" always means 2026-12-08


def score(got, gold):
    """Compare the model's intents with the gold (correct) answer.

    got:  list of {"name", "slots"} from the model, or None if it failed 3 times
    gold: list of [intent_name, {slot: value}] from the test file
    Returns (intent_exact, slots_right, slots_total).
    """
    got = got or []                                     # a failed run scores as "no intents"
    # sorted() so the order of intents does not matter, only which ones were found
    exact = sorted(i["name"] for i in got) == sorted(g[0] for g in gold)
    right = total = 0
    for name, slots in gold:
        # find the model's slots for this intent; empty if it missed the intent
        predicted = next((i["slots"] for i in got if i["name"] == name), {})
        for key, value in slots.items():
            total += 1                                  # one gold slot value to check
            right += str(predicted.get(key, "")).lower() == value.lower()   # True counts as 1
    return exact, right, total


def main():
    # --- read the command-line options ---
    ap = argparse.ArgumentParser()
    ap.add_argument("--prompt", default="prompts/system_v1.txt")   # which prompt version to test
    ap.add_argument("--label", default="v1")                       # name used in the log and output
    ap.add_argument("--model", default="qwen2.5:3b")
    ap.add_argument("--log", default="logs/eval_scratch.jsonl")
    args = ap.parse_args()

    # --- load the fixed test cases ---
    cases = json.loads(Path("tests/understanding_cases.json").read_text(encoding="utf-8"))
    logger = Logger(args.log, run=f"understand:{args.label}")      # tags every log line with this run
    llm = OllamaLLM(logger, args.model)

    # one counter per kind: [cases, intent_exact correct, slots right, slots total]
    by_kind = defaultdict(lambda: [0, 0, 0, 0])
    for c in cases:
        got = understand(llm, c["text"], TODAY, args.prompt)       # ask the model
        exact, right, total = score(got, c["gold"])                # compare with the gold answer
        row = by_kind[c["kind"]]
        row[0] += 1; row[1] += exact; row[2] += right; row[3] += total
        if not exact or right < total:                             # print every mistake
            print("FAIL:", c["text"], "->", got)

    # --- print the summary, one line per kind and one for everything ---
    print(f"\n{args.label} on {args.model}")
    for kind, (n, ex, r, t) in by_kind.items():
        print(f"  {kind:13s} cases={n:2d}  intent_exact={ex}/{n}  slots={r}/{t}")
    n = sum(v[0] for v in by_kind.values()); ex = sum(v[1] for v in by_kind.values())
    r = sum(v[2] for v in by_kind.values()); t = sum(v[3] for v in by_kind.values())
    print(f"  ALL           cases={n:2d}  intent_exact={ex}/{n}  slots={r}/{t}")

    # --- tokens come from the LOG, not from memory, so the numbers are traceable ---
    in_tok = out_tok = 0
    for line in Path(args.log).read_text(encoding="utf-8").splitlines():
        rec = json.loads(line)
        if rec["run"] == logger.run and rec["kind"] == "llm":      # only this run's model calls
            in_tok += rec["prompt_tokens"]; out_tok += rec["output_tokens"]
    print(f"  tokens in={in_tok} out={out_tok}")


if __name__ == "__main__":
    main()