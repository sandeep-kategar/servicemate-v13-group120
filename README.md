# ServiceMate: Apartment Society Helpdesk

Group 120, Variant V13: apartment society helpdesk with a shared family account.

## Service description

Users are residents of an apartment society. Two family members can share one account.
ServiceMate does three main things:
1. Books, checks and cancels the clubhouse.
2. Checks maintenance dues and raises complaints.
3. Remembers household facts (shared) and each person's private facts and history.

It must never change data without the customer's confirmation, claim success after a failure,
show one member's private data to another, or answer outside society matters.

## Setup
Requires Python 3.10+ and [Ollama](https://ollama.com) running locally.

    pip install -r requirements.txt
    ollama pull qwen2.5:3b

## Run the tests (no model needed)
    python -m pytest -q

## Evaluate a prompt version (needs Ollama running)
    python -m experiments.eval_understanding --prompt prompts/system_v2.txt --label v2

## Project layout 
- `servicemate/db.py`: SQLite tables and synthetic seed data
- `servicemate/tools.py`: tools with validation, ownership checks and business rules
- `servicemate/actions.py`: confirmation step and duplicate protection
- `servicemate/logger.py`, `llm.py`: logging and the Ollama client
- `servicemate/schema.py`, `understand.py`: structured output, checks and retry
- `prompts/`: system prompt versions
- `tests/`: unit tests and the understanding test set