"""Score one prompt setup on the fixed understanding test set.

Usage examples:
  python -m experiments.eval_understanding --prompt prompts/system_v3.txt --label v3-ground
  python -m experiments.eval_understanding --prompt prompts/system_v3.txt --ground off --label v3-noground
  python -m experiments.eval_understanding --prompt prompts/system_v2.txt --fewshot prompts/fewshot.txt --label v2-fewshot
  python -m experiments.eval_understanding --prompt prompts/system_v3.txt --label t0.7 --temperature 0.7 --repeats 3

Metrics (each one maps to a real failure):
  intent_exact - the set of intent names matches the gold answer exactly.
                 A missed or extra intent means a wrong or missing action.
  slot_acc     - share of gold slot values the model got right.
  invented     - slot values (date, slot, booking_id, category) the model produced that the customer
                 never gave. A guessed value could book the wrong thing.
  tokens       - prompt + output tokens, i.e. the cost of this setup (read from the log).
Repeats use seeds 42, 43, ... so we can see how much the result varies.
"""
import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path

from servicemate.llm import OllamaLLM
from servicemate.logger import Logger
from servicemate.understand import understand

TODAY = "2026-12-07"   # fixed session date, so "tomorrow" always means 2026-12-08
GUESSABLE = {"date", "slot", "booking_id", "category"}   # slots a model may wrongly make up


def score(got, gold):
    """Compare the model's intents with the gold (correct) answer.

    got:  list of {"name", "slots"} from the model, or None if it failed 3 times
    gold: list of [intent_name, {slot: value}] from the test file
    Returns (intent_exact, slots_right, slots_total, invented).
    """
    got = got or []                                     # a failed run scores as "no intents"
    exact = sorted(i["name"] for i in got) == sorted(g[0] for g in gold)   # order does not matter
    right = total = invented = 0
    gold_slots = {name: slots for name, slots in gold}
    for name, slots in gold:
        predicted = next((i["slots"] for i in got if i["name"] == name), {})
        for key, value in slots.items():
            total += 1                                  # one gold slot value to check
            right += str(predicted.get(key, "")).lower() == value.lower()
    for item in got:                                    # values produced but never asked for
        wanted = gold_slots.get(item["name"], {})
        invented += sum(1 for k in item["slots"] if k in GUESSABLE and k not in wanted)
    return exact, right, total, invented


def run_once(llm, cases, args, seed, show_failures):
    """Run every case once with one seed. Returns {kind: [cases, exact, slots right, slots total, invented]}."""
    by_kind = defaultdict(lambda: [0, 0, 0, 0, 0])
    for c in cases:
        got = understand(llm, c["text"], TODAY, args.prompt, args.fewshot, args.temperature, seed,
                         ground=(args.ground == "on"))
        exact, right, total, invented = score(got, c["gold"])
        row = by_kind[c["kind"]]
        row[0] += 1; row[1] += exact; row[2] += right; row[3] += total; row[4] += invented
        if show_failures and (not exact or right < total or invented):
            print("FAIL:", c["text"], "->", got)
    return by_kind


def main():
    # --- read the command-line options ---
    ap = argparse.ArgumentParser()
    ap.add_argument("--prompt", default="prompts/system_v3.txt")
    ap.add_argument("--fewshot", default=None)          # optional examples file
    ap.add_argument("--label", default="v3")            # name used in the log and output
    ap.add_argument("--model", default="qwen2.5:3b")
    ap.add_argument("--temperature", type=float, default=0.0)
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--ground", choices=["on", "off"], default="on")   # code check that drops unsupported values
    ap.add_argument("--log", default="logs/eval.jsonl")
    args = ap.parse_args()

    cases = json.loads(Path("tests/understanding_cases.json").read_text(encoding="utf-8"))
    log_file = Path(args.log)
    lines_before = len(log_file.read_text(encoding="utf-8").splitlines()) if log_file.exists() else 0   # a repeated run must not double count
    logger = Logger(args.log, run=f"understand:{args.label}")   # tags every log line with this run
    llm = OllamaLLM(logger, args.model)

    exact_pct, slot_pct, invented_total, last = [], [], [], None
    for i in range(args.repeats):
        by_kind = run_once(llm, cases, args, 42 + i, show_failures=(i == 0))   # print mistakes once
        n = sum(v[0] for v in by_kind.values()); ex = sum(v[1] for v in by_kind.values())
        r = sum(v[2] for v in by_kind.values()); t = sum(v[3] for v in by_kind.values())
        exact_pct.append(ex / n); slot_pct.append(r / t if t else 1.0)
        invented_total.append(sum(v[4] for v in by_kind.values()))
        last = by_kind

    # --- summary: per kind for the last repeat, then the spread across repeats ---
    print(f"\n{args.label} on {args.model} (temperature {args.temperature}, ground {args.ground}, repeats {args.repeats})")
    for kind, (n, ex, r, t, inv) in last.items():
        print(f"  {kind:13s} cases={n:2d}  intent_exact={ex}/{n}  slots={r}/{t}  invented={inv}")
    print(f"  intent_exact over repeats: mean={statistics.mean(exact_pct):.3f} "
          f"min={min(exact_pct):.3f} max={max(exact_pct):.3f}")
    print(f"  slot_acc     over repeats: mean={statistics.mean(slot_pct):.3f} "
          f"min={min(slot_pct):.3f} max={max(slot_pct):.3f}")
    print(f"  invented values per repeat: {invented_total}")

    # --- tokens come from the LOG, not from memory, so the numbers are traceable ---
    in_tok = out_tok = 0
    for line in Path(args.log).read_text(encoding="utf-8").splitlines()[lines_before:]:
        rec = json.loads(line)
        if rec["run"] == logger.run and rec["kind"] == "llm":      # only this run's model calls
            in_tok += rec["prompt_tokens"]; out_tok += rec["output_tokens"]
    print(f"  tokens in={in_tok} out={out_tok} (all repeats; per repeat in={in_tok // args.repeats})")

    # --- keep the numbers for the report builder ---
    Path("results").mkdir(exist_ok=True)
    Path(f"results/eval_{args.label}.json").write_text(json.dumps({
        "label": args.label, "model": args.model, "prompt": args.prompt, "fewshot": args.fewshot,
        "temperature": args.temperature, "ground": args.ground, "repeats": args.repeats,
        "by_kind": {k: {"cases": v[0], "intent_exact": v[1], "slots_right": v[2], "slots_total": v[3], "invented": v[4]}
                    for k, v in last.items()},
        "intent_exact_mean": statistics.mean(exact_pct), "slot_acc_mean": statistics.mean(slot_pct),
        "invented_per_repeat": invented_total, "tokens_in": in_tok, "tokens_out": out_tok}, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
