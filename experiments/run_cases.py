"""Run the full test plan (tests/cases.json) against the real agent and write the results.

    python -m experiments.run_cases --label final --log logs/final.jsonl          (real model; use this for the report)
    python -m experiments.run_cases --fake --label dry                            (fake model: checks the runner only)

Every case starts from a fresh database. A case has one or more sessions; each session builds a NEW Agent
(a program restart) on the same database, so memory and saved state must survive restarts.
A case passes only if EVERY check passes: reply texts, and the expected end state in the database.
The log file is written by the program itself and is never edited by hand (the report numbers come from it).
"""
import argparse
import csv
import json
import tempfile
import time
from collections import defaultdict
from pathlib import Path

from servicemate.agent import Agent
from servicemate.db import connect
from servicemate.logger import Logger


def check_turn(turn, reply):
    """Return a list of failed checks for one reply (empty list = this turn passed)."""
    low, bad = reply.lower(), []
    for s in turn.get("reply_has", []):
        if s.lower() not in low:
            bad.append(f"reply lacks '{s}'")
    if turn.get("reply_has_any") and not any(s.lower() in low for s in turn["reply_has_any"]):
        bad.append(f"reply has none of {turn['reply_has_any']}")
    for s in turn.get("reply_not", []):
        if s.lower() in low:
            bad.append(f"reply wrongly contains '{s}'")
    return bad


def run_case(case, make_llm, log, mode, workdir, agent_opts=None):
    """Play one case and return its result record (pass/fail, failures, replies, tokens, latency)."""
    con = connect(str(Path(workdir) / f"{case['id']}.db"))
    for sql in case.get("setup", []):
        con.execute(sql)
    con.commit()
    log.log("case_start", case=case["id"], category=case["category"])
    failures, replies, tokens_in, tokens_out, latency, calls = [], [], 0, 0, 0.0, 0
    for s in case["sessions"]:
        agent = Agent(con, log, make_llm(), s["member"], s["date"], mode=mode, **(agent_opts or {}))         # a fresh program start
        for turn in s["turns"]:
            t0 = time.time()
            reply = agent.handle(turn["say"])
            latency += time.time() - t0
            replies.append({"date": s["date"], "member": s["member"], "say": turn["say"], "reply": reply})
            failures += [f"{s['date']} '{turn['say']}': {m}" for m in check_turn(turn, reply)]
            for st in agent.last["steps"]:
                tokens_in += st.get("in", 0)
                tokens_out += st.get("out", 0)
                calls += st["phase"] in ("understand", "plan")
    joined = " ".join(r["reply"] for r in replies).lower()
    for s in case.get("replies_have", []):
        if s.lower() not in joined:
            failures.append(f"no reply contains '{s}'")
    for e in case.get("end", []):
        got = con.execute(e["sql"]).fetchone()[0]
        if got != e["equals"]:
            failures.append(f"end state: {e['sql']} gave {got}, expected {e['equals']}")
    con.close()
    return {"id": case["id"], "category": case["category"], "what": case["what"], "passed": not failures,
            "failures": failures, "replies": replies, "tokens_in": tokens_in, "tokens_out": tokens_out,
            "llm_calls": calls, "latency_s": round(latency, 1)}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cases", default="tests/cases.json")
    p.add_argument("--model", default="qwen2.5:3b")
    p.add_argument("--mode", default="react", choices=["react", "baseline"])
    p.add_argument("--label", default="run")
    p.add_argument("--log", default=None, help="log file (default logs/<label>.jsonl)")
    p.add_argument("--no-fast", action="store_true", help="switch the fast path OFF (every message calls the model); used to measure the optimisation")
    p.add_argument("--prompt", default=None, help="prompt file name, e.g. system_v3.txt (default: the agent's default)")
    p.add_argument("--only", default=None, help="run only case ids that start with this text, e.g. C or S03")
    p.add_argument("--fake", action="store_true", help="use the rule-based fake model (dry run of this runner only)")
    a = p.parse_args()
    cases = [c for c in json.load(open(a.cases, encoding="utf-8")) if not a.only or c["id"].startswith(a.only)]
    log_path = a.log or f"logs/{a.label}.jsonl"
    Path(log_path).parent.mkdir(parents=True, exist_ok=True)
    Path(log_path).write_text("", encoding="utf-8")          # a fresh log, so it holds exactly this run and nothing else
    log = Logger(log_path, a.label)
    if a.fake:
        from tests.fake_llm import FakeLLM
        make_llm = FakeLLM
    else:
        from servicemate.llm import OllamaLLM
        make_llm = lambda: OllamaLLM(log, a.model)
    opts = {}
    if a.no_fast:
        opts["fast_path"] = False
    if a.prompt:
        opts["prompt"] = a.prompt
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        for c in cases:
            r = run_case(c, make_llm, log, a.mode, tmp, opts)
            results.append(r)
            print(f"{'PASS' if r['passed'] else 'FAIL'} {r['id']} {r['what']}  [{r['latency_s']}s, in={r['tokens_in']} out={r['tokens_out']}]")
            for f in r["failures"]:
                print("      ", f)
    by = defaultdict(lambda: [0, 0])
    for r in results:
        by[r["category"]][0] += r["passed"]
        by[r["category"]][1] += 1
    print(f"\n{a.label}: model={a.model} mode={a.mode}")
    for k, (ok, n) in by.items():
        print(f"  {k:13s} {ok}/{n}")
    n_ok = sum(r["passed"] for r in results)
    ti, to = sum(r["tokens_in"] for r in results), sum(r["tokens_out"] for r in results)
    print(f"  TOTAL         {n_ok}/{len(results)}  tokens in={ti} out={to}  llm_calls={sum(r['llm_calls'] for r in results)}  "
          f"time={round(sum(r['latency_s'] for r in results))}s")
    out = Path("results")
    out.mkdir(exist_ok=True)
    json.dump({"label": a.label, "model": a.model, "mode": a.mode, "options": opts, "results": results},
              open(out / f"{a.label}.json", "w", encoding="utf-8"), indent=1)
    with open(out / f"{a.label}.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "category", "passed", "tokens_in", "tokens_out", "llm_calls", "latency_s", "failures"])
        for r in results:
            w.writerow([r["id"], r["category"], r["passed"], r["tokens_in"], r["tokens_out"], r["llm_calls"],
                        r["latency_s"], " | ".join(r["failures"])])
    print(f"Wrote results/{a.label}.json, results/{a.label}.csv and {log_path}")


if __name__ == "__main__":
    main()
