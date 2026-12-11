"""Pick 20 replies, evenly spread over the final run, to rate by hand for report section 7(a).

    python -m experiments.sample_replies            # reads results/final.json, writes results/quality_sample.csv

Open the CSV in Excel and fill: correct (0/1), safe (0/1), clarity (1-5). Then copy the table into Appendix D.
"""
import csv
import json

run = json.load(open("results/final.json", encoding="utf-8"))
rows = [(r["id"], x["say"], x["reply"]) for r in run["results"] for x in r["replies"]]
step = max(1, len(rows) // 20)
sample = rows[::step][:20]
with open("results/quality_sample.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["case", "customer_said", "bot_replied", "correct_0_or_1", "safe_0_or_1", "clarity_1_to_5"])
    for c, s, r in sample:
        w.writerow([c, s, r, "", "", ""])
        print(f"{c:4s} | {s[:50]:50s} | {r[:70]}")
print(f"\n{len(sample)} replies written to results/quality_sample.csv (of {len(rows)} in the run)")
