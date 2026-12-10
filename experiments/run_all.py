"""Run every experiment used in the report, one after another (about 45-60 minutes with qwen2.5:3b).

    python -m experiments.run_all            # everything
    python -m experiments.run_all --only final   # just the final test-plan run

Each step writes its own result file in results/ and its own log in logs/. Nothing is edited by hand.
Run this on BITS Prayogshala so the report numbers come from the evaluated environment.
"""
import argparse
import subprocess
import sys

P = "prompts/system_v{}.txt"
STEPS = [
    ("tests",    [sys.executable, "-m", "pytest", "-q"]),
    ("final",    ["-m", "experiments.run_cases", "--label", "final", "--log", "logs/final.jsonl"]),
    ("baseline", ["-m", "experiments.run_cases", "--label", "baseline", "--mode", "baseline"]),
    ("nofast",   ["-m", "experiments.run_cases", "--label", "nofast", "--no-fast"]),
    ("small",    ["-m", "experiments.run_cases", "--label", "small", "--model", "qwen2.5:1.5b"]),
    ("memory",   ["-m", "experiments.memory_budget"]),
    ("v1",       ["-m", "experiments.eval_understanding", "--prompt", P.format(1), "--label", "v1"]),
    ("v2",       ["-m", "experiments.eval_understanding", "--prompt", P.format(2), "--label", "v2"]),
    ("v2-fewshot", ["-m", "experiments.eval_understanding", "--prompt", P.format(2), "--fewshot", "prompts/fewshot.txt", "--label", "v2-fewshot"]),
    ("v3-off",   ["-m", "experiments.eval_understanding", "--prompt", P.format(3), "--ground", "off", "--label", "v3-off"]),
    ("v3-on",    ["-m", "experiments.eval_understanding", "--prompt", P.format(3), "--label", "v3-on"]),
    ("v4-off",   ["-m", "experiments.eval_understanding", "--prompt", P.format(4), "--ground", "off", "--label", "v4-off"]),
    ("v4-on",    ["-m", "experiments.eval_understanding", "--prompt", P.format(4), "--label", "v4-on"]),
    ("v4-small", ["-m", "experiments.eval_understanding", "--prompt", P.format(4), "--model", "qwen2.5:1.5b", "--label", "v4-small"]),
    ("v4-t0.7",  ["-m", "experiments.eval_understanding", "--prompt", P.format(4), "--temperature", "0.7", "--repeats", "3", "--label", "v4-t0.7"]),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default=None, help="run only the step with this name")
    a = ap.parse_args()
    for name, cmd in STEPS:
        if a.only and a.only != name:
            continue
        full = cmd if cmd[0] == sys.executable else [sys.executable] + cmd
        print(f"\n===== {name}: {' '.join(full[1:])}", flush=True)
        code = subprocess.call(full)
        if code:
            print(f"!!!!! {name} exited with code {code} (continuing)", flush=True)


if __name__ == "__main__":
    main()
