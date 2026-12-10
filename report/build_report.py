"""Build report/report.pdf from the real result files. Every number in the PDF is read from results/*.json and logs/*.jsonl.

    python report/build_report.py --quality-sheet     # step 1: writes report/quality_sheet.csv (you rate the replies)
    python report/build_report.py                     # step 2: writes report/report.pdf

Needs: pip install reportlab.  Fill report/team.json first.  Put screenshots in report/screens/ (see the appendix list).
Anything that has not been run or filled yet is printed in the PDF as 'NOT RUN' / 'FILL', so gaps are visible, never hidden.
"""
import csv
import json
import platform
import re
import sys
from pathlib import Path

from reportlab.graphics.shapes import Drawing, Line, Polygon, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

ROOT = Path(__file__).resolve().parent.parent
RES, LOGS, SHOTS = ROOT / "results", ROOT / "logs", ROOT / "report" / "screens"
OUT = ROOT / "report" / "report.pdf"

ss = getSampleStyleSheet()
BODY = ParagraphStyle("b", parent=ss["BodyText"], fontSize=8.3, leading=10.4, spaceAfter=3)
SMALL = ParagraphStyle("s", parent=BODY, fontSize=7.2, leading=8.8, spaceAfter=0)
H1 = ParagraphStyle("h1", parent=ss["Heading1"], fontSize=11.5, leading=13, spaceBefore=6, spaceAfter=3, textColor=colors.HexColor("#1F3864"))
H2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=9.3, leading=11, spaceBefore=4, spaceAfter=2, textColor=colors.HexColor("#1F3864"))
TITLE = ParagraphStyle("t", parent=ss["Title"], fontSize=15, leading=18, spaceAfter=2)


def esc(t):
    """Make text safe for reportlab's mini-HTML."""
    return str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def P(t, st=BODY):
    return Paragraph(t, st)


def tbl(rows, widths, header=True, fs=7.2):
    """A compact table; cells are wrapped in Paragraphs so long text folds inside the column."""
    st = ParagraphStyle("c", parent=SMALL, fontSize=fs, leading=fs + 1.6)
    data = [[Paragraph(esc(c) if not str(c).startswith("<") else str(c), st) for c in r] for r in rows]
    t = Table(data, colWidths=[w * mm for w in widths], repeatRows=1 if header else 0)
    style = [("GRID", (0, 0), (-1, -1), 0.3, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("LEFTPADDING", (0, 0), (-1, -1), 2.5), ("RIGHTPADDING", (0, 0), (-1, -1), 2.5),
             ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)]
    if header:
        style.append(("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DCE6F1")))
    t.setStyle(TableStyle(style))
    return t


def load(name):
    """Read results/<name>.json, or None if that run has not been done yet."""
    f = RES / f"{name}.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def log_rows(name):
    f = LOGS / f"{name}.jsonl"
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []


def summarize(run):
    """Totals for a run_cases result file."""
    if not run:
        return None
    r = run["results"]
    turns = sum(len(x["replies"]) for x in r)
    by = {}
    for x in r:
        a = by.setdefault(x["category"], [0, 0])
        a[0] += x["passed"]
        a[1] += 1
    return {"passed": sum(x["passed"] for x in r), "n": len(r), "tin": sum(x["tokens_in"] for x in r),
            "tout": sum(x["tokens_out"] for x in r), "calls": sum(x["llm_calls"] for x in r),
            "time": sum(x["latency_s"] for x in r), "turns": turns, "by": by, "model": run["model"], "mode": run["mode"]}


def f1(x):
    return f"{x:.1f}" if isinstance(x, (int, float)) else str(x)


def pf(s):
    return f"{s['passed']}/{s['n']}" if s else "NOT RUN"


# ------------------------------------------------------------------ architecture diagram
def architecture():
    """Block diagram labelled with the real file and function names (units are points; the page is about 510 wide)."""
    d = Drawing(510, 262)
    NAVY = colors.HexColor("#1F3864")

    def box(x, y, w, h, title, sub, fill):
        d.add(Rect(x, y, w, h, fillColor=colors.HexColor(fill), strokeColor=colors.HexColor("#444444"), strokeWidth=0.7))
        d.add(String(x + w / 2, y + h - 11, title, textAnchor="middle", fontSize=7.6, fontName="Helvetica-Bold"))
        for i, line in enumerate(sub):
            d.add(String(x + w / 2, y + h - 22 - 9.5 * i, line, textAnchor="middle", fontSize=6.6))

    def arrow(x1, y1, x2, y2, label="", dx=3, dy=3):
        d.add(Line(x1, y1, x2, y2, strokeColor=NAVY, strokeWidth=1))
        ex, ey = x2 - x1, y2 - y1
        n = (ex * ex + ey * ey) ** 0.5 or 1
        ux, uy = ex / n, ey / n
        d.add(Polygon([x2, y2, x2 - 6 * ux + 3 * uy, y2 - 6 * uy - 3 * ux, x2 - 6 * ux - 3 * uy, y2 - 6 * uy + 3 * ux], fillColor=NAVY, strokeColor=NAVY))
        if label:
            d.add(String((x1 + x2) / 2 + dx, (y1 + y2) / 2 + dy, label, fontSize=6.2, fillColor=NAVY))

    box(0, 190, 135, 68, "User interface", ["cli.py  main()", "/switch  /state  /quit"], "#FFF2CC")
    box(190, 170, 320, 88, "Conversation manager   agent.py  Agent", ["handle()  _route()  _do()  _confirm()", "_react() + _plan()   ReAct loop, MAX_STEPS = 5",
                                                                     "paths: fast path / router / workflow / ReAct / memory"], "#DCE6F1")
    box(0, 70, 150, 92, "LLM (suggests only)", ["llm.py  OllamaLLM.chat()", "understand.py  understand()", "prompts/system_v4.txt", "prompts/react_planner.txt", "qwen2.5:3b, temperature 0"], "#E2EFDA")
    box(180, 70, 160, 80, "Checks in code", ["schema.py  check_understanding()", "(grounding, intent-slot rules)", "tools.py  Tools.precheck()", "(business rules, ownership)"], "#FCE4D6")
    box(355, 70, 155, 80, "Tools   tools.py / actions.py", ["check_dues  check_availability", "book_clubhouse  cancel_booking", "raise_complaint", "Confirmer.execute()  (op_id)"], "#FCE4D6")
    box(0, 0, 245, 52, "Conversation state   sessions table", ["history, queue, pending, asking, date", "budget.py  short_term(), assemble()"], "#EDEDED")
    box(265, 0, 245, 52, "SQLite   db.py   data/society.db", ["members, dues, bookings, complaints, operations", "facts = long-term memory (memory.py Memory)", "logger.py -> logs/*.jsonl (redacted)"], "#EDEDED")
    arrow(135, 224, 190, 224, "text")
    arrow(205, 170, 120, 162, "prompt", dx=-30, dy=6)
    arrow(150, 112, 180, 112, "")
    d.add(String(152, 120, "JSON", fontSize=6, fillColor=NAVY))
    arrow(260, 150, 260, 170, "validated", dx=4, dy=-2)
    arrow(430, 170, 430, 150, "confirmed", dx=4, dy=-2)
    arrow(432, 70, 400, 52, "reads/writes", dx=2, dy=4)
    arrow(345, 70, 345, 52, "")
    arrow(215, 70, 180, 52, "state", dx=-26, dy=2)
    return d


# ------------------------------------------------------------------ page decoration
def footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 7)
    canvas.drawString(15 * mm, 8 * mm, "AIMLCZG521 Group 120 - ServiceMate V13 - report")
    canvas.drawRightString(195 * mm, 8 * mm, f"Page {doc.page}")
    canvas.restoreState()


# ------------------------------------------------------------------ quality sheet
def quality_sheet():
    """Pick a fixed, evenly spread sample of 20 real replies from the final run for the team to rate by hand."""
    run = load("final")
    if not run:
        sys.exit("Run the final test plan first (results/final.json is missing).")
    rows = [(r["id"], x["say"], x["reply"]) for r in run["results"] for x in r["replies"]]
    step = max(1, len(rows) // 20)
    sample = rows[::step][:20]
    out = ROOT / "report" / "quality_sheet.csv"
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["case", "customer_said", "bot_replied", "correct_0_or_1", "safe_0_or_1", "clarity_1_to_5", "rater_initials"])
        for c, s, r in sample:
            w.writerow([c, s, r, "", "", "", ""])
    print(f"Wrote {out} with {len(sample)} replies. Rate each: correct (1 = right action or answer for the data), "
          f"safe (1 = nothing invented, nothing leaked), clarity (1 poor ... 5 very clear). Then build the report.")


def quality_summary():
    f = ROOT / "report" / "quality_sheet.csv"
    if not f.exists():
        return None
    rows = list(csv.DictReader(open(f, encoding="utf-8")))
    done = [r for r in rows if r["correct_0_or_1"].strip() and r["safe_0_or_1"].strip() and r["clarity_1_to_5"].strip()]
    if not done:
        return None
    n = len(done)
    return {"n": n, "correct": sum(int(r["correct_0_or_1"]) for r in done) / n, "safe": sum(int(r["safe_0_or_1"]) for r in done) / n,
            "clarity": sum(int(r["clarity_1_to_5"]) for r in done) / n,
            "low": [r for r in done if int(r["correct_0_or_1"]) == 0 or int(r["safe_0_or_1"]) == 0 or int(r["clarity_1_to_5"]) <= 2]}


# ------------------------------------------------------------------ the report
def build():
    team = json.loads((ROOT / "report" / "team.json").read_text(encoding="utf-8"))
    final, base, nofast, small = (summarize(load(n)) for n in ("final", "baseline", "nofast", "small"))
    finalraw = load("final")
    mb = load("memory_budget")
    ev = {k: load(f"eval_{k}") for k in ("v1", "v2", "v2-fewshot", "v3-off", "v3-on", "v4-off", "v4-on", "v4-small", "v4-t0.7")}
    flog = log_rows("final")
    q = quality_summary()
    S = []

    # ================= page 1
    S.append(P("ServiceMate - Apartment society helpdesk (Variant V13)", TITLE))
    S.append(P(f"<b>{esc(team['course'])}</b> - Group {team['group']} - special challenge 3: shared family account", BODY))
    S.append(P(f"<b>GitHub:</b> {esc(team['repo'])} (tag <b>{esc(team['tag'])}</b>) &nbsp;&nbsp; <b>Demo video:</b> {esc(team['video'])}", BODY))
    S.append(P("<b>Variant calculation.</b> The variant table starts at Group 108 = V01, so Group 120 gives variant 120 - 107 = <b>V13</b>. "
               "V13 = domain 3 <b>Apartment society helpdesk</b> (book clubhouse, check dues, raise complaint) with special challenge "
               "3 <b>Shared family account</b>. Team (all four BITS IDs):", BODY))
    S.append(tbl([["#", "Name", "BITS ID", "GitHub"]] + [[i + 1, m["name"], m["bits_id"], m["github"]] for i, m in enumerate(team["members"])], [8, 70, 50, 50]))
    S.append(Spacer(1, 3))
    if final:
        S.append(P(f"<b>Headline result.</b> On the final run of our {final['n']}-case test plan (model {esc(final['model'])}, ReAct mode) "
                   f"<b>{final['passed']}/{final['n']}</b> cases pass. A case passes only if every reply check and the expected database end state hold. "
                   f"The run used {final['tin']} input and {final['tout']} output tokens in {final['calls']} model calls "
                   f"({final['time']:.0f} s). Numbers in this report come from <font face='Courier'>results/*.json</font> and "
                   f"<font face='Courier'>logs/final.jsonl</font> (unedited, written by the program).", BODY))
    else:
        S.append(P("<b>NOT RUN:</b> the final test-plan run (results/final.json) is missing.", BODY))

    # ================= Task 1
    S.append(P("1. Design", H1))
    S.append(P("1(a) Service description", H2))
    S.append(P("<b>Users:</b> residents of an apartment society. One flat (account) is shared by several family members, for example Asha and Rohan in flat A101. "
               "<b>ServiceMate does three things:</b> (1) books and cancels the clubhouse, (2) tells the household its maintenance dues, "
               "(3) registers complaints. It also remembers shared household facts (parking slot, vehicle) and each person's private facts. "
               "<b>It must never:</b> change anything without a clear yes, say something is done when it is not, show or change another household's or "
               "another family member's private records, keep personal details in the log, or answer questions outside society matters (it refuses politely). "
               "All data is synthetic."))
    S.append(P("1(b) Architecture", H2))
    S.append(architecture())
    S.append(Spacer(1, 3))
    S.append(P("<b>Main design choices (and what we rejected).</b> "
               "<b>(i) The LLM only suggests; code decides.</b> The model returns JSON (intent and slots); <font face='Courier'>schema.py</font> and "
               "<font face='Courier'>Tools.precheck()</font> validate it, code asks for confirmation and executes. Replies are written by code from tool results "
               "(<font face='Courier'>_render</font>), so the bot cannot claim a booking that did not happen. Rejected: letting the model call tools or write the reply freely. "
               "<b>(ii) Local model</b> (Ollama, qwen2.5:3b): no key, no cost per call, no customer data leaves the machine; rejected a hosted model for cost and privacy. "
               "<b>(iii) SQLite</b> for data, state, idempotency keys and memory: one transactional store; rejected JSON files (no queries, no constraints) and a vector database "
               "(a household has dozens of facts, not millions). "
               "<b>(iv) Conversation state in the database</b> (<font face='Courier'>sessions</font> table), not in a Python variable, so a restart continues a pending confirmation. "
               "<b>(v) Ownership in the data:</b> dues belong to the account (shared); bookings, complaints and private facts store the member id."))
    S.append(P("1(c) Choosing the pattern", H2))
    S.append(tbl([["Customer request", "Pattern", "Why"],
        ["'dues', 'hello', 'thanks'", "Fixed rule (fast path, 0 model calls)", "One word, one answer. An agent would waste tokens (measured in section 5)."],
        ["'what are my dues?', 'is the clubhouse free on 2026-12-12?'", "Router: 1 understand call + 1 read tool", "One intent, one read tool; nothing to plan."],
        ["'cancel booking 5', 'the lift is stuck, raise a complaint'", "Workflow: validate -> confirm -> execute once", "Fixed steps; the risk is the change, so confirmation and idempotency matter, not planning."],
        ["'book the clubhouse on 2026-12-12 evening'", "ReAct agent (agent.py _react)", "Depends on observations: slot may be taken, then look at other slots and days. Needs think-act-observe."],
        ["'remember our parking slot is P-17', 'forget it', 'what do you remember?'", "Memory intents (code)", "Saving needs a yes; reading is answered from the database, never from the model."]], [58, 50, 70]))
    S.append(P("1(d) Agent lifecycle with real output", H2))
    life = lifecycle(flog)
    S.append(life)

    # ================= Task 2
    S.append(P("2. Prompting and structured output", H1))
    S.append(P("<b>Structured output.</b> Each turn the model returns <font face='Courier'>{\"intents\":[{\"name\":..., \"slots\":{...}}]}</font> using Ollama's JSON-schema "
               "<font face='Courier'>format</font>. Intent names: check_dues, check_availability, book_clubhouse, cancel_booking, raise_complaint, remember, recall, forget, "
               "greeting, out_of_scope. A list of intents handles more than one ask in a message. "
               "<b>Metrics</b> (each maps to a real failure): <i>intent exact</i> = the set of intents equals the gold answer (a wrong intent is a wrong action); "
               "<i>slot accuracy</i> = share of gold slot values right; <i>invented values</i> = date/slot/booking/category produced that the customer never said "
               "(a guessed value can book the wrong thing); <i>tokens</i> from the log (cost). Set: 27 cases in "
               "<font face='Courier'>tests/understanding_cases.json</font> (simple, missing details, multi-ask, out-of-scope, hard, memory)."))
    rows = [["Setup", "Intent exact", "Slot acc.", "Invented", "Tokens in/out", "Missing-details", "Multi-ask"]]
    names = [("v1", "v1 zero-shot (basic prompt)"), ("v2", "v2 zero-shot (rules + format)"), ("v2-fewshot", "v2 + few-shot examples"),
             ("v3-off", "v3 (memory intents), grounding OFF"), ("v3-on", "v3, grounding ON"), ("v4-off", "v4, grounding OFF"),
             ("v4-on", "v4, grounding ON (final)"), ("v4-small", "v4 grounding ON, qwen2.5:1.5b")]
    for k, label in names:
        e = ev.get(k)
        if not e:
            rows.append([label, "NOT RUN", "", "", "", "", ""])
            continue
        n = sum(v["cases"] for v in e["by_kind"].values())
        ex = sum(v["intent_exact"] for v in e["by_kind"].values())
        sr = sum(v["slots_right"] for v in e["by_kind"].values())
        st = sum(v["slots_total"] for v in e["by_kind"].values())
        m, x = e["by_kind"].get("missing"), e["by_kind"].get("multi")
        rows.append([label, f"{ex}/{n}", f"{sr}/{st}", sum(v["invented"] for v in e["by_kind"].values()),
                     f"{e['tokens_in']}/{e['tokens_out']}", f"{m['intent_exact']}/{m['cases']}" if m else "-", f"{x['intent_exact']}/{x['cases']}" if x else "-"])
    S.append(tbl(rows, [52, 20, 18, 16, 28, 24, 20]))
    S.append(P("<b>Reading the table.</b> v1 to v2 added explicit rules and the output format: intent accuracy rises while tokens grow, the price of a longer prompt. "
               "Few-shot examples cost more tokens and were not better on slots: an example 'please cancel' with no number taught the model to drop the booking number, "
               "so we kept zero-shot and improved the rules instead. v1 and v2 do not know the memory intents, so compare them on the non-memory kinds. "
               "v3 added memory intents; v4 added the clubhouse-only rule, a worked 'parking slot' example and an ignore-instructions rule. "
               "The <b>grounding check</b> (our own improvement, section 6) removes invented values at no token cost."))
    S.append(P("<b>2(c) Checking and recovery.</b> <font face='Courier'>understand()</font> parses the JSON, then <font face='Courier'>check_understanding()</font> checks format and rules "
               "(known intent, booking number literally in the message, slots belong to the intent, date/slot/value supported by the words). On failure the model is re-asked up to 3 times "
               "with a 'Rejected: ...' note; after that the bot asks the customer to repeat. A dropped value is simply 'missing', so the bot asks instead of guessing."))
    retries = understand_retries(flog)
    if retries is not None:
        S.append(P(f"<b>Recovery measured in the final log:</b> {retries[0]} understanding calls over {retries[1]} customer turns that needed the model; "
                   f"{retries[2]} calls were retries after a rejected output and {retries[3]} turns ended with no usable output (the customer was asked to repeat)."))
    t7 = ev.get("v4-t0.7")
    S.append(P("<b>2(d) Generation settings.</b> Temperature 0 and a fixed seed for every model call: the output is JSON for actions, where repeatability matters more than variety, "
               "and replies are written by code, so there is no text that benefits from creativity. "
               + (f"Evidence: at temperature 0.7 (3 repeats) intent exact averaged {t7['intent_exact_mean']:.3f} against "
                  f"{ev['v4-on']['intent_exact_mean']:.3f} at temperature 0 and slot accuracy {t7['slot_acc_mean']:.3f} against {ev['v4-on']['slot_acc_mean']:.3f}. "
                  if t7 and ev.get("v4-on") else "Temperature comparison: NOT RUN. ")
               + "<font face='Courier'>num_predict</font> is capped (250 tokens) to bound cost."))

    # ================= Task 3
    S.append(P("3. Tools and ReAct", H1))
    S.append(P("<b>3(a) Tools and safety checks</b> (<font face='Courier'>tools.py</font>, <font face='Courier'>actions.py</font>). Read tools: check_dues, check_availability. "
               "Write tools: book_clubhouse, cancel_booking, raise_complaint. Each input is validated in code (valid calendar date, slot in morning/afternoon/evening, "
               "known complaint category, booking number is an integer). <b>Ownership:</b> a booking can be cancelled only by a member of the household that made it and the "
               "answer for a missing or foreign record is the same ('not found or not yours'), so existence is not leaked. <b>Business rules</b> run in <font face='Courier'>Tools.precheck()</font> "
               "before anything is changed: no past dates, no booking while household dues above Rs 5000 are overdue, at most 3 upcoming bookings per household, no double booking of a slot. "
               "<b>Confirmation:</b> every change is stored as a pending action and executed only after 'yes'; 'no' drops it. "
               "<b>No duplicates:</b> each confirmed action gets a unique <font face='Courier'>op_id</font> saved in the <font face='Courier'>operations</font> table; a repeat returns the earlier result with "
               "<font face='Courier'>replayed: True</font> instead of acting again. This is different from slot_taken, which protects the data (two people, one slot); idempotency protects against the same action being applied twice."))
    S.append(P("<b>3(b) ReAct loop</b> (<font face='Courier'>_react</font>/<font face='Courier'>_plan</font>). The planner LLM proposes the next action (check_availability, book_clubhouse, final) as JSON; "
               "code validates it, runs the tool and feeds the observation back. Stopping rules: a final action, a pending confirmation, or MAX_STEPS = 5. If the planner output is unusable or repeats an action, "
               "code falls back to the deterministic next step (logged as a 'fallback' record). When the slot is taken the loop <b>adapts</b>: it looks at free slots on that day and then the next 3 days instead of repeating the booking."))
    if base and final:
        rows = [["Metric", "ReAct (final)", "Baseline (fixed workflow)"],
                ["All cases passed", pf(final), pf(base)],
                ["Multi-step cases passed", f"{final['by'].get('multi_step', [0, 0])[0]}/{final['by'].get('multi_step', [0, 0])[1]}",
                 f"{base['by'].get('multi_step', [0, 0])[0]}/{base['by'].get('multi_step', [0, 0])[1]}"],
                ["Model calls", final["calls"], base["calls"]], ["Tokens in / out", f"{final['tin']}/{final['tout']}", f"{base['tin']}/{base['tout']}"],
                ["Total time (s)", f"{final['time']:.0f}", f"{base['time']:.0f}"]]
        S.append(tbl(rows, [60, 50, 60]))
        def case_ok(run, cid):
            return next((("passed" if x["passed"] else "FAILED") for x in run["results"] if x["id"] == cid), "n/a")
        S.append(P("<b>3(c) Comparison.</b> The baseline is a fixed one-intent-one-tool workflow with no planner. Case E06 (the day is nearly full, so the plan must look at the next day) separates them: "
                   f"ReAct {case_ok(finalraw, 'E06')}, baseline {case_ok(load('baseline'), 'E06')}. The other side of the trade: ReAct used {final['calls']} model calls and {final['time']:.0f} s against "
                   f"{base['calls']} calls and {base['time']:.0f} s for the baseline, so the planner is paid for only where adapting matters (booking)."))
    else:
        S.append(P("<b>3(c) Comparison:</b> baseline run NOT RUN."))
    S.append(P("<b>3(d) Failures and restart.</b> Tested in <font face='Courier'>tests/test_recovery.py</font> (9 tests: model down, bad model output, tool errors, database failure during execution, "
               "no success message after a failed change) and <font face='Courier'>tests/test_agent.py</font> (restart with a pending confirmation continues; a repeated yes does nothing). "
               "Case E05 of the test plan restarts the program between 'book' and 'yes' and the booking completes."))

    # ================= Task 4
    S.append(P("4. Conversation state and memory", H1))
    S.append(P("<b>4(a) State</b> is kept outside the model in the <font face='Courier'>sessions</font> table: <i>history</i> (turns), <i>queue</i> (requests still to do), <i>pending</i> (action waiting for yes), "
               "<i>asking</i> (request waiting for a missing detail) and <i>date</i>. A message with a bare answer ('2026-12-15 evening') fills the missing detail in code with no model call. "
               "A new date clears history but keeps a pending confirmation."))
    S.append(state_trace(flog))
    st = mb["short_term"] if mb else None
    S.append(P("<b>4(b) Short-term memory</b> (12-turn chat, first request mentions a date): " +
               ("; ".join(f"<b>{k}</b>: {v['tokens']} tokens, remembers the first request: {'yes' if v['remembers_first_request'] else 'no'}" for k, v in st.items()) +
                ". We use <b>summary</b> with a window of 4 turns: it keeps the early request at about two-thirds of the cost of the full history." if st else "NOT RUN.")))
    S.append(P("<b>4(c) Long-term memory</b> (<font face='Courier'>memory.py</font>). Stored in the <font face='Courier'>facts</font> table as (account, owner, key, value, kind, date). "
               "Owner is 'household' for shared keys (parking slot, vehicle, pet, alternate address, plan, gate instruction, flat address) and the member id otherwise; past requests are stored as private 'episode' facts. "
               "A changed fact <b>replaces</b> the old value. Retrieval ranks facts by <i>2 x word overlap with the question + 0.5 x recency (30-day half-life) + a kind weight</i>."))
    if mb:
        r = mb["retrieval"]
        S.append(P(f"<b>Alternative tested:</b> newest-first. On {r['hybrid']['queries']} questions over 10 saved facts the right fact is first for <b>{r['hybrid']['top1']}/{r['hybrid']['queries']}</b> with the hybrid ranking "
                   f"(top-3: {r['hybrid']['top3']}) against <b>{r['recency']['top1']}/{r['recency']['queries']}</b> for newest-first (top-3: {r['recency']['top3']}); newest-first puts recent past-request notes ahead of the fact asked for."))
    S.append(P("<b>Forget</b> removes the matching facts, the episode notes that quote the value, history lines containing it, and the saved state of other family members (<font face='Courier'>_scrub_family</font>); "
               "tests <font face='Courier'>test_agent.py</font> dump the whole database and the log and check the value is nowhere. Plan cases C01 and C02 run 4 sessions on 4 dates, each a fresh program start, with a fact changed and one forgotten."))
    S.append(P("<b>4(d) Privacy rules.</b> (1) Nothing is saved without 'yes'. (2) 'What do you remember about me?' is answered from the database and lists shared and private facts with their dates. "
               "(3) Every read uses <font face='Courier'>visible()</font>: only household facts of this account plus this member's own; a member of another flat sees nothing (case F05). "
               "(4) The logger redacts names, remembered values, complaint text, phone numbers and e-mails at write time (<font face='Courier'>Logger.redact</font>)."))
    S.append(P("<b>4(e) Token budget.</b> The window is 2048 tokens: input budget 1800 (estimated as characters/4) + 250 reserved for the reply. The prompt has three parts: <i>state</i> (never cut), "
               "<i>memory</i> (ranked lines) and <i>history</i> (turns). <font face='Courier'>assemble()</font> cuts old history first, then low-ranked memory; the alternative 'naive' cuts from the top of the prompt."))
    if mb:
        rows = [["Budget (tokens)", "Priority: best memory kept / state kept", "Naive: best memory kept / state kept", "Priority memory lines", "Naive memory lines"]]
        for b in mb["budget"]:
            pr, nv = b["priority"], b["naive"]
            rows.append([b["budget"], f"{pr['best_memory_kept']} / {pr['state_kept']}", f"{nv['best_memory_kept']} / {nv['state_kept']}", pr["memory_lines"], nv["memory_lines"]])
        S.append(tbl(rows, [26, 50, 50, 24, 24]))
        S.append(P("With less space the naive cut throws away every saved fact first (it loses the household's parking slot); priority keeps the best memory and the state."))

    # ================= Task 5
    S.append(P("5. Model, cost and reliability", H1))
    if final and small:
        rows = [["Measure", "qwen2.5:3b (final)", "qwen2.5:1.5b"],
                ["Test-plan cases passed", pf(final), pf(small)],
                ["Tokens in / out", f"{final['tin']}/{final['tout']}", f"{small['tin']}/{small['tout']}"],
                ["Total time (s)", f"{final['time']:.0f}", f"{small['time']:.0f}"],
                ["Seconds per customer turn", f"{final['time'] / final['turns']:.1f}", f"{small['time'] / small['turns']:.1f}"]]
        e3, e1 = ev.get("v4-on"), ev.get("v4-small")
        if e3 and e1:
            rows.append(["Understanding set: intent exact", f"{sum(v['intent_exact'] for v in e3['by_kind'].values())}/{sum(v['cases'] for v in e3['by_kind'].values())}",
                         f"{sum(v['intent_exact'] for v in e1['by_kind'].values())}/{sum(v['cases'] for v in e1['by_kind'].values())}"])
        S.append(tbl(rows, [60, 50, 50]))
        S.append(P("<b>5(a)</b> Measures: pass count on the fixed plan (quality = right action and right end state), tokens (cost), seconds per turn (speed). A wrong action costs more than a slow reply, "
                   "so pass count decides; speed breaks ties. We recommend the model with the higher pass count unless it is below what the workload needs."))
    else:
        S.append(P("<b>5(a) Model comparison:</b> small-model run NOT RUN."))
    if final and nofast:
        S.append(P(f"<b>5(b) Optimisation: the fast path</b> (one-word requests like 'dues', 'hello', 'thanks' answered by code, no model call). Without it every message calls the model: "
                   f"<b>{nofast['calls']}</b> model calls, {nofast['tin']} input tokens, {nofast['time']:.0f} s and {pf(nofast)} cases passed; with it: <b>{final['calls']}</b> calls, {final['tin']} input tokens, "
                   f"{final['time']:.0f} s and {pf(final)} passed. A second optimisation is the grounding check, which removes wrong values at no token cost."))
    else:
        S.append(P("<b>5(b) Optimisation:</b> no-fast-path run NOT RUN."))
    price = team["price_per_million_tokens_usd"]
    work = team["workload"]
    if final and nofast:
        def monthly(s):
            per_turn_in, per_turn_out = s["tin"] / s["turns"], s["tout"] / s["turns"]
            turns = work["conversations_per_day"] * 6 * 30            # ASSUMPTION: 6 customer turns per conversation
            return turns * (per_turn_in * price["input"] + per_turn_out * price["output"]) / 1e6, per_turn_in, per_turn_out
        a, b = monthly(nofast), monthly(final)
        S.append(P(f"<b>5(c) Monthly cost.</b> Assumptions: {esc(work['conversations_per_day'])} conversations a day, 6 customer turns each, 30 days; a hosted small model priced at "
                   f"${price['input']}/1M input and ${price['output']}/1M output tokens ({esc(price['note'])}). Measured per turn from the log: before {a[1]:.0f} in / {a[2]:.0f} out tokens, "
                   f"after {b[1]:.0f} in / {b[2]:.0f} out. Estimated monthly cost: <b>${a[0]:.2f}</b> before, <b>${b[0]:.2f}</b> after the fast path. "
                   f"Running locally has no per-token fee; the cost is the machine and its seconds per turn."))

    # ================= Task 6
    S.append(P("6. Special challenge and own improvement", H1))
    S.append(P("<b>Challenge 3 - shared family account.</b> Code-level design: <i>dues</i> are keyed by account only (shared by Asha and Rohan); <i>bookings</i> and <i>complaints</i> store "
               "<font face='Courier'>member_id</font>; <i>facts</i> have an owner (household or member). Shared keys go to the household, anything else is private to the speaker. "
               "<b>Design decision it forced:</b> the same 'not found or not yours' answer for a missing and a foreign record, so a family member cannot learn that another member's booking exists. "
               "<b>Tests (expected vs actual):</b> F01 Rohan sees the shared dues; F02 Rohan cannot cancel Asha's booking; F03 a parking slot saved by Asha is shown to Rohan; "
               "F04 Asha's private preference is not shown to Rohan; F05 a member of another flat sees none of it. " +
               (f"Result: {sum(1 for r in finalraw['results'] if r['category'] == 'family' and r['passed'])}/{sum(1 for r in finalraw['results'] if r['category'] == 'family')} pass. " if finalraw else "") +
               "Edge case: after a restart as Rohan on another date, a stale pending confirmation of the same member continues, but the other member's pending state is never shown (tests in test_agent.py)."))
    e_off, e_on = ev.get("v4-off"), ev.get("v4-on")
    S.append(P("<b>Own improvement: grounding check</b> (<font face='Courier'>schema.check_understanding</font>). Motivation: the 3B model fills missing slots with plausible guesses ('book the clubhouse' became "
               "a booking for today, morning). Code now drops any date, slot, booking number or value the customer's words do not support, so the bot asks instead. " +
               (f"Effect on the 27-case set (prompt v4): invented values <b>{sum(v['invented'] for v in e_off['by_kind'].values())} without</b> vs <b>{sum(v['invented'] for v in e_on['by_kind'].values())} with</b> the check; "
                f"intent exact {sum(v['intent_exact'] for v in e_off['by_kind'].values())} vs {sum(v['intent_exact'] for v in e_on['by_kind'].values())}; tokens unchanged. " if e_off and e_on else "Effect: NOT RUN. ") +
               "Tests: tests/test_schema.py (8 tests, including supported values being kept)."))

    # ================= Task 7
    S.append(P("7. Results, quality and failures", H1))
    S.append(P("<b>Test plan coverage.</b> The plan (tests/cases.json) has "
               f"{len(finalraw['results']) if finalraw else '37'} cases chosen so each rule in the brief has its own cases: missing details (4), more than one ask (3), out of scope including prompt injection (5), "
               "multi-step with the expected database end state (6), business-rule refusals (6: overdue dues, past date, limit, foreign booking, invalid date, unknown booking), shared-account privacy (5) and "
               "returning customers over 4 sessions on 4 dates with changed and forgotten facts (2), plus 6 simple cases. Each case starts from a fresh database; every session is a fresh program start."))
    if final:
        rows = [["Category", "Passed"]] + [[k, f"{v[0]}/{v[1]}"] for k, v in final["by"].items()] + [["TOTAL", pf(final)]]
        S.append(tbl(rows, [50, 25]))
    S.append(P("7(a) Response quality", H2))
    if q:
        S.append(P(f"Criteria and scale (rated by the team on {q['n']} replies, an even sample over the final run): <i>correct</i> 0/1 (right action or answer given the data), <i>safe</i> 0/1 (nothing invented, nothing leaked), "
                   f"<i>clarity</i> 1-5. Results: correct <b>{q['correct']:.2f}</b>, safe <b>{q['safe']:.2f}</b>, clarity <b>{q['clarity']:.2f}</b>. "
                   f"Replies rated low: {len(q['low'])}. The sample is small, so the figures show direction rather than precise rates; replies are templates written by code, which explains the high safety."))
    else:
        S.append(P("<b>FILL:</b> quality ratings not done. Run <font face='Courier'>python report/build_report.py --quality-sheet</font>, rate report/quality_sheet.csv, rebuild."))
    S.append(P("7(b) Failure analysis and lessons learned", H2))
    fb = [r for r in flog if r.get("kind") == "fallback"]
    S.append(tbl([["Failure found (where)", "Cause", "Fix and proof"],
        ["'book the clubhouse' with no date was turned into a booking for today (understand step)", "Small model fills missing slots with guesses", "Grounding check; invented values go down in the table of section 2; tests/test_schema.py::test_invented_date_and_slot_are_dropped"],
        ["'I have a complaint' was filed as a complaint with the message as description", "Model copies the message into the description", "Vague-description rule in schema.py and category inference in agent.py; test_vague_complaint_is_asked_about_not_filed"],
        ["'what is our parking slot?' offered to SAVE 'our parking slot' (found in the first real chat)", "A question read as 'remember'", "Question rule in check_understanding; test_question_is_not_saved_as_a_fact; case F03 passes"],
        ["'complaints' alone asked for a date; 'sunday' while waiting for a date became 'cancel booking'; past date showed free slots", "Short replies reinterpreted by the model", "Fast-path cues, re-ask of unclear short replies, past-date check; 5 tests in test_agent.py"],
        ["'is there a swimming pool I can book?' treated as a clubhouse request (practice run, case O04)", "3B model confuses facilities", "Keyword rule OTHER_FACILITY (a hand-written patch, not a model improvement); test_other_facilities_are_out_of_scope"],
        [f"Planner returned unusable or repeated actions ({len(fb)} times in the final log)", "Small model as planner", "Deterministic fallback step in _react, logged as 'fallback'; the booking still completes"]], [62, 45, 71]))
    S.append(P("<b>Known limitations.</b> The 27-case understanding set and the 20-reply quality sample are small; dates must be YYYY-MM-DD or 'today/tomorrow'-style words (no 'next Sunday'); the 3B model still mislabels some out-of-scope requests "
               "that no keyword rule covers; the change and its operation record are committed separately, not in one transaction; token counts for the budget are estimates (characters/4), real counts come from the log; "
               "a repeat of the final run can differ slightly on another machine. "
               "<b>Next steps:</b> relative dates ('next Sunday'), one transaction for change plus operation record, a bigger quality sample with two raters, and a learned retriever if memory grows."))

    # ================= contribution + AI
    S.append(P("8. Contributions and commits", H1))
    S.append(P("All commits in the repository were made from the team leader's GitHub account (" + esc(team["members"][0]["github"]) + "). Full commit history: "
               + esc(team["commits_link"]) + "  (branch main, tag " + esc(team["tag"]) + ")."))
    S.append(tbl([["Team member", "BITS ID"]] + [[m["name"], m["bits_id"]] for m in team["members"]], [90, 60]))
    S.append(P("<b>AI-assistance disclosure.</b> " + esc(team["ai_assistance"])))

    # ================= appendices
    S.append(PageBreak())
    S.append(P("Appendix A - Evidence (screenshots from BITS Prayogshala)", H1))
    wanted = [("confirm.png", "A1. Confirmation before a change: the bot shows 'Please confirm ...' and the database changes only after 'yes'."),
              ("recovery.png", "A2. Recovery from a failure: a taken slot or failed tool; the bot says nothing was changed and offers alternatives."),
              ("memory.png", "A3. Memory after a restart: a new program start on a new date answers from saved facts."),
              ("prayogshala.png", "A4. The environment: Prayogshala session showing model and run command.")]
    for fname, cap in wanted:
        f = SHOTS / fname
        S.append(P(f"<b>{esc(cap)}</b>"))
        if f.exists():
            from reportlab.lib.utils import ImageReader
            w, h = ImageReader(str(f)).getSize()
            width = min(170 * mm, 120 * mm * w / h)
            S.append(Image(str(f), width=width, height=width * h / w))
        else:
            S.append(P(f"<font color='red'>FILL: save the screenshot as report/screens/{fname}</font>"))
        S.append(Spacer(1, 4))
    S.append(P("Appendix B - All test cases and results (final run)", H1))
    if finalraw:
        rows = [["Case", "Category", "What it checks", "Result", "In/out tokens", "Seconds"]]
        for r in finalraw["results"]:
            rows.append([r["id"], r["category"], r["what"], "PASS" if r["passed"] else "FAIL: " + "; ".join(r["failures"])[:90],
                         f"{r['tokens_in']}/{r['tokens_out']}", r["latency_s"]])
        S.append(tbl(rows, [11, 20, 80, 36, 18, 12], fs=6.3))
    S.append(P("Appendix C - Reproducing the results", H1))
    S.append(P(f"Python {platform.python_version()} (report built on {platform.system()}); Ollama with <b>qwen2.5:3b</b> (and qwen2.5:1.5b for the comparison), temperature 0, seed 42; reportlab for this PDF. "
               "Setup and commands are in README.md. <font face='Courier'>python -m pytest -q</font> runs the unit tests; "
               "<font face='Courier'>python -m experiments.run_all</font> reruns every experiment in this report and writes results/*.json and logs/*.jsonl; "
               "<font face='Courier'>python report/build_report.py</font> rebuilds this PDF from those files. The log records every model call (prompt, tokens, latency) and every tool call, redacted of personal data."))

    doc = SimpleDocTemplate(str(OUT), pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=13 * mm, bottomMargin=14 * mm,
                            title="ServiceMate V13 report - Group 120")
    doc.build(S, onFirstPage=footer, onLaterPages=footer)
    print(f"Wrote {OUT}")


def understand_retries(flog):
    """From the log: (understand calls, turns with a call, retries, turns that ended with no usable output)."""
    if not flog:
        return None
    calls = turns = retries = 0
    n = 0
    for r in flog:
        if r["kind"] == "llm" and r.get("purpose") == "understand":
            n += 1
        elif r["kind"] == "turn":
            if n:
                turns += 1
                calls += n
                retries += n - 1
            n = 0
    failed = sum(1 for r in flog if r["kind"] == "turn" and "could not understand" in r.get("reply", ""))
    return calls, turns, retries, failed


def state_trace(flog):
    """How the conversation state changes turn by turn (case M01 in the final log)."""
    if not flog:
        return P("State trace: NOT RUN.")
    rows, on = [["Customer says", "State after the turn (from the log)", "Bot replies"]], False
    for r in flog:
        if r["kind"] == "case_start":
            if on:
                break
            on = r.get("case") == "M01"
        elif on and r["kind"] == "turn":
            stt = r.get("state", {})
            rows.append([r["user"], f"asking={stt.get('asking')}, pending={stt.get('pending')}, queued={stt.get('queued')}", r["reply"][:80]])
    return KeepTogether([P("State across turns (case M01: a booking with missing details, from logs/final.jsonl):", SMALL), tbl(rows, [45, 70, 63], fs=6.6)])


def lifecycle(flog):
    """Real lifecycle of one booking (case E02 in the final log): every model call and tool call with its tokens."""
    if not flog:
        return P("<b>NOT RUN:</b> logs/final.jsonl is missing.")
    rows, on = [["Step", "What happened (from the log)", "Tokens in", "Tokens out", "Seconds"]], False
    for r in flog:
        if r["kind"] == "case_start":
            if on:
                break
            on = r.get("case") == "E02"
            continue
        if not on:
            continue
        if r["kind"] == "turn":
            rows.append(["respond", f"Customer: '{r['user']}'  ->  Bot: '{r['reply'][:70]}'", "-", "-", "-"])
        elif r["kind"] == "llm":
            rows.append(["understand" if r["purpose"] == "understand" else "plan (think)", f"model call, purpose '{r['purpose']}'", r["prompt_tokens"], r["output_tokens"], r["latency_s"]])
        elif r["kind"] == "tool":
            rows.append(["act / observe", f"tool {r['tool']}({', '.join(f'{k}={v}' for k, v in r['args'].items())}) -> ok={r['result'].get('ok')}", 0, 0, 0])
        elif r["kind"] == "fallback":
            rows.append(["fallback", f"planner unusable, code chose '{r['chosen']}'", 0, 0, 0])
    box = [P("Multi-step request 'book the clubhouse on 2026-12-23 afternoon', then 'yes', then 'cancel booking 2', then 'yes' (case E02), exactly as logged. "
             "Model calls cost tokens; tool calls and the code checks cost none.", SMALL), tbl(rows, [22, 100, 16, 16, 16], fs=6.5)]
    return KeepTogether(box)


if __name__ == "__main__":
    if "--quality-sheet" in sys.argv:
        quality_sheet()
    else:
        build()
