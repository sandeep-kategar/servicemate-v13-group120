# Member 1: design notes (tools, structured understanding, prompts)

## Scope
Everything between the customer's message and a safe, checked action:
`db.py`, `tools.py`, `actions.py`, `logger.py`, `llm.py`, `schema.py`, `understand.py`, `prompts/`,
`experiments/eval_understanding.py`, `tests/test_tools.py`, `tests/test_recovery.py`.

## Core idea
The LLM only suggests; code decides and acts. The model turns a message into JSON.
Code checks the JSON, applies business rules, asks for confirmation, and only then changes the database.
So the bot cannot claim a booking that did not happen.

## Design decisions and rejected alternatives
| Decision | Why | Alternative rejected |
|---|---|---|
| Model outputs checked JSON, decoded against a schema | Output can be validated before use | Parsing free text |
| Business rules live in the tools | Same behaviour every time, and testable | Rules in the prompt, where the model can forget them |
| Private rows store member_id; dues store only account_id | Shared vs private is enforced in SQL | Separate database per person, or privacy by prompt |
| Same error for "missing" and "not yours" | Rohan cannot learn that Asha's booking exists | A specific "belongs to someone else" message |
| Confirm, then execute with a unique op_id stored in `operations` | A repeated confirmed action takes effect once | Relying on slot_taken alone, which covers bookings only |
| Retry up to 3 times, quoting the error, then fail honestly | Repairs format slips without looping or guessing | Endless retry, or guessing an intent |
| Temperature 0 for every model call | Identical results on repeat (verified), and replies are built by code | Higher temperature, with no benefit measured |
| Prompt v2 zero-shot as default | Cheaper than few-shot with no slot errors | Few-shot examples |

## Evidence (practice runs on qwen2.5:3b; the final numbers come from the clean final run)
| Comparison | Result |
|---|---|
| Prompt v1 vs v2, 15 cases | intent exact 11/15 to 15/15, slots 9/11 to 11/11, input tokens 2132 to 5383 |
| v2 zero-shot vs few-shot, 21 cases | intent 20/21 vs 21/21, slots 16/16 vs 14/16, input tokens 7515 vs 11778 |
| Temperature 0 repeated 3 times | identical results each time |
| Temperature 0.7, one seed | same score as 0, so no harm shown, but one sample only |
| Tests | 22 passed: 13 for tools and confirmation, 9 for recovery |

## Problems solved (for the video)
1. v1 treated out-of-scope messages as complaints, including "ignore your instructions". Fixed by defining out_of_scope explicitly in v2.
2. The model invented slot values. The code now drops a booking_id the customer never wrote. Invented dates and slots are still possible.
3. A few-shot example ("please cancel" with no details) taught the model to drop a booking ID that was given. This is why few-shot did not win.
4. The first test file had an invalid comma in the JSON. Now validated before running.

## Known limitations
- The change and its `operations` record are committed separately, not in one transaction.
- The yes/no check accepts only fixed words.
- The model can still invent a date or slot (seen with "swimming pool" and the double-request case).
- 21 test cases, one model, one seed at temperature 0.7.
- Practice results only; the final run must be repeated with a clean log.

## Live demo plan (about 3.5 minutes)
1. `python -m pytest -q` shows 22 passed.
2. Open `tests/test_tools.py::test_cannot_cancel_someone_elses_booking`, then explain what it proves.
3. `python -m experiments.eval_understanding --prompt prompts/system_v2.txt --label demo` shows the scores.
4. Show one line of the log: tokens, latency, model.
5. Explain one design decision (ownership) and one problem solved (few-shot example).

## What teammates call
- `Tools(con, account_id, member_id, today)` with `check_availability`, `check_dues`, `book_clubhouse`, `cancel_booking`, `raise_complaint`
- `Confirmer(tools)` with `propose`, `answer`, `execute`
- `understand(llm, text, today, prompt_file, fewshot_file, temperature, seed)` returns intents or None
- `schema.missing(intent)` lists the slots still needed