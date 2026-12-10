# ServiceMate: Apartment Society Helpdesk

AIMLCZG521 Conversational AI, Group Assignment 1. **Group 120, Variant V13**: apartment society helpdesk,
special challenge 3 (shared family account). All data is synthetic.

## What it does

Users are residents of an apartment society. Several family members can share one account (flat).
ServiceMate does three main things:
1. Books, checks and cancels the clubhouse.
2. Checks the household's maintenance dues.
3. Raises complaints.

It also remembers shared household facts (parking slot, vehicle ...) and each person's private facts and history.
It must never change data without a clear "yes", say something is done when it is not, show one household's data
(or a member's private data) to someone else, keep personal details in the log, or answer outside society matters.

## Setup

Requires Python 3.10+ and [Ollama](https://ollama.com) with the model pulled:

    pip install -r requirements.txt
    ollama pull qwen2.5:3b
    ollama pull qwen2.5:1.5b        # only for the model comparison

If Ollama is not on this computer, set `OLLAMA_URL` (see `.env.example`). No API keys are used.

## Run

Chat (members M1 Asha and M2 Rohan share flat A101; M3 Kiran is in B204; M4 Meera has overdue dues):

    python -m servicemate.cli --member M1 --date 2026-12-07 --trace
    python -m servicemate.cli --member M2 --date 2026-12-08        # a new start on a new date: memory comes from the database

Commands inside the chat: `/switch M2`, `/state`, `/quit`. `--mode baseline` runs the fixed-workflow baseline instead of ReAct.
The database is `data/society.db` (created on the first run, not committed).

## Tests and experiments

    python -m pytest -q                                    # unit tests, no model needed (fake model for our own code)
    python -m experiments.run_cases --label final --log logs/final.jsonl    # the 37-case test plan on the real model
    python -m experiments.run_all                          # every experiment used in the report (about 45-60 min)
    python -m experiments.memory_budget                    # memory retrieval / token budget comparisons (no model)
    python -m experiments.eval_understanding --prompt prompts/system_v4.txt --label v4-on    # prompt comparison

Results go to `results/*.json|csv`; every model call and tool call is logged to `logs/*.jsonl` (written by the program, never edited;
personal values are redacted at write time). The report numbers are read from these files.

## Report

    python report/build_report.py --quality-sheet     # writes report/quality_sheet.csv; rate the replies
    python report/build_report.py                     # writes report/report.pdf

`report/team.json` holds the team details; screenshots go in `report/screens/`.

## Project layout

- `servicemate/cli.py`: chat interface
- `servicemate/agent.py`: conversation manager: routing, fast path, workflow, ReAct loop, confirmation, memory intents, state in the database
- `servicemate/understand.py`, `schema.py`: structured output (JSON), checks, grounding, retry; `prompts/`: prompt versions v1 to v4 and the planner prompt
- `servicemate/tools.py`, `actions.py`: tools with validation, ownership checks, business rules, confirmation and duplicate protection
- `servicemate/memory.py`, `budget.py`: long-term memory (shared/private, ranking, forget) and token budget / short-term strategies
- `servicemate/db.py`: SQLite tables and synthetic seed data; `logger.py`, `llm.py`: redacting logger and the Ollama client
- `tests/`: unit tests, the 37-case plan (`cases.json`) and the 27-case understanding set; `experiments/`: runners; `docs/`: design notes

## Known limitations

Dates must be `YYYY-MM-DD` or simple words such as today / tomorrow; the 3B model can still misread unusual out-of-scope requests;
a change and its operation record are committed separately (not in one transaction); token counts used for the budget are estimates
(characters / 4), the real counts come from the log.
