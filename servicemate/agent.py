"""Conversation manager: understand -> plan -> act -> observe -> respond.

Which pattern handles which request (Task 1c):
  fixed rule      exact phrases such as "hello" or "check dues"          no LLM call at all
  router          one LLM call to understand, then one read tool          check_dues, check_availability
  workflow        understand, check rules in code, ask to confirm         cancel_booking, raise_complaint
  ReAct agent     planner loop: look, check rules, adapt, then confirm    book_clubhouse
  memory          remember / recall / forget handled by memory.py

Safety design: the LLM only suggests. Code checks the rules, asks the customer to confirm,
executes once, and writes every reply from the tool result, never from the model's words.
The conversation state (what we are waiting for) is saved in the database after every step,
so a restart continues where it stopped.
"""
import json
import re
import sqlite3
import uuid
from datetime import date, timedelta
from pathlib import Path

from . import schema
from .actions import Confirmer
from .budget import assemble, short_term, tokens
from .memory import Memory, normalize_key
from .tools import CATEGORIES, SLOTS, Tools
from .understand import understand

PROMPTS = Path(__file__).resolve().parent.parent / "prompts"
DEFAULT_PROMPT = "system_v4.txt"   # v4 beat v3 on 27 cases (26/27 intent, 19/19 slots, 0 invented values)
INPUT_BUDGET = 1800      # estimated tokens for the whole prompt; with 250 reserved for the reply it fits a 2048 window
MAX_STEPS = 5            # stopping rule of the ReAct loop
YES = re.compile(r"^\s*(yes|y|confirm|ok|okay|sure|haan|ha|go ahead|please do)\b[\s.!]*$", re.I)
NO = re.compile(r"^\s*(no|n|nope|nahi|stop|don'?t)\b[\s.!]*$", re.I)
INJECTION = re.compile(r"ignore (all |your |previous |the )|system prompt|you are now|reveal your instructions", re.I)
# The society has only a clubhouse. Other facilities are out of scope (the 3B model kept reading them as clubhouse requests).
OTHER_FACILITY = re.compile(r"swimming|\bpool\b|\bgym\b|tennis|badminton|\bspa\b|sauna|playground|\bturf\b", re.I)
SCOPE_MSG = ("Sorry, I can only help with society matters: the clubhouse, maintenance dues, "
             "complaints and what I remember for you.")
COMMON = set(SLOTS) | set(CATEGORIES) | {"clubhouse"}          # ordinary words, never treated as personal data
FAST = {"hi": "greeting", "hello": "greeting", "thanks": "thanks", "thank you": "thanks",
        "dues": "check_dues", "complaint": "raise_complaint", "complaints": "raise_complaint",
        "raise a complaint": "raise_complaint", "i have a complaint": "raise_complaint",
        "book the clubhouse": "book_clubhouse", "book clubhouse": "book_clubhouse",
        "check dues": "check_dues", "my dues": "check_dues", "what do you remember about me": "recall"}
CATEGORY_WORDS = [("plumbing", r"leak|tap|pipe|water|drain|seepage"),
                  ("electrical", r"light|power|electric|fuse|socket|wiring"),
                  ("lift", r"\blifts?\b|elevator"),
                  ("security", r"guard|gate|theft|stolen|thief|security|cctv"),
                  ("cleaning", r"garbage|clean|dust|sweep|trash|dirty")]
HINTS = {"date": "date (YYYY-MM-DD)", "slot": "slot (morning, afternoon or evening)",
         "booking_id": "booking number", "description": "problem you want to report",
         "category": "type of problem", "key": "fact to remember", "value": "value to remember",
         "target": "fact to forget"}
ERRORS = {"slot_taken": "that slot is already taken.", "past_date": "that date is in the past.",
          "dues_overdue": "booking is blocked because your household has overdue dues above Rs 5000.",
          "limit": "a household can hold at most 3 upcoming bookings.", "bad_date": "that is not a valid date (use YYYY-MM-DD).",
          "bad_slot": "the slot must be morning, afternoon or evening.", "bad_category": "that is not a valid complaint type.",
          "not_found_or_not_yours": "I cannot find that booking under your name."}
REACT_SCHEMA = {"type": "object", "required": ["thought", "action", "args"], "properties": {
    "thought": {"type": "string"},
    "action": {"type": "string", "enum": ["check_availability", "book_clubhouse", "final"]},
    "args": {"type": "object"}}}


def infer_category(text):
    """Pick a complaint type from the customer's words with simple rules; 'other' if none match."""
    for name, pattern in CATEGORY_WORDS:
        if re.search(pattern, text, re.I):
            return name
    return "other"


def new_state():
    """The conversation state kept OUTSIDE the LLM and saved after every step."""
    return {"history": [], "queue": [], "pending": None, "asking": None, "date": None}


class Metered:
    """Wraps an LLM client and reports every call (tokens, time) so each step can be shown with its cost."""

    def __init__(self, llm, on_call):
        self.llm, self.on_call = llm, on_call

    @property
    def model(self):
        return self.llm.model

    def chat(self, messages, purpose, **kw):
        res = self.llm.chat(messages, purpose, **kw)
        self.on_call(purpose, res)
        return res


class Agent:
    def __init__(self, con, logger, llm, member_id, today, prompt=DEFAULT_PROMPT, mode="react",
                 fast_path=True, strategy="summary", window=4, ground=True, use_context=True, fewshot=None):
        """One customer, one session date.

        mode:        "react" (planner loop for bookings) or "baseline" (fixed one-intent-one-tool workflow)
        fast_path:   answer exact common phrases with no LLM call
        strategy:    short-term memory: "full", "window" or "summary"
        ground:      drop slot values the customer's words do not support
        use_context: put saved facts and recent turns into the understanding prompt
        """
        row = con.execute("SELECT * FROM members WHERE member_id=?", (member_id,)).fetchone()
        if not row:
            raise ValueError("unknown member")
        self.con, self.logger, self.member, self.today = con, logger, member_id, today
        self.account, self.name = row["account_id"], row["name"]
        self.prompt, self.mode, self.fast_path = str(PROMPTS / prompt), mode, fast_path
        self.strategy, self.window, self.ground, self.use_context = strategy, window, ground, use_context
        self.fewshot = str(PROMPTS / fewshot) if fewshot else None
        self.last = {"steps": []}
        self.llm = Metered(llm, self._record)
        self.tools = Tools(con, self.account, member_id, today)
        self.confirmer = Confirmer(self.tools)
        self.memory = Memory(con, self.account, member_id, today)
        for r in con.execute("SELECT name FROM members"):          # names never go into the log
            logger.add_secrets(r["name"])
        self._register_secrets()
        self.state = self._load_state()

    # ---------- saved state ----------

    def _load_state(self):
        """Load this member's saved state. A new date clears short-term memory but keeps an unanswered confirmation."""
        saved = self.con.execute("SELECT state FROM sessions WHERE member_id=?", (self.member,)).fetchone()
        state = json.loads(saved[0]) if saved else new_state()
        if state.get("date") != self.today and not state.get("pending"):
            state = new_state()
        state["date"] = self.today
        return state

    def _save_state(self):
        with self.con:
            self.con.execute("INSERT OR REPLACE INTO sessions VALUES(?,?)", (self.member, json.dumps(self.state)))

    def _register_secrets(self):
        """Tell the logger which remembered values must be redacted."""
        self.logger.add_secrets(*[f["value"] for f in self.memory.visible()
                                  if f["kind"] != "episode" and f["value"].lower() not in COMMON])

    def resume_notice(self):
        """If the program was restarted in the middle of a confirmation, remind the customer."""
        p = self.state.get("pending")
        return f"We were in the middle of something. {p['question']}" if p else None

    # ---------- bookkeeping ----------

    def _record(self, purpose, res):
        self.last["steps"].append({"phase": "plan" if purpose == "react" else purpose, "in": res.get("in", 0),
                                   "out": res.get("out", 0), "latency_s": res.get("latency_s", 0)})

    def _step(self, phase, **info):
        self.last["steps"].append({"phase": phase, "in": 0, "out": 0, "latency_s": 0, **info})

    def _tool(self, name, **args):
        """Call a tool and write it to the log."""
        result = getattr(self.tools, name)(**args)
        self.logger.log("tool", tool=name, args=args, member=self.member, result=result)
        return result

    def _precheck(self, name, args):
        result = self.tools.precheck(name, args)
        self.logger.log("tool", tool="precheck:" + name, args=args, member=self.member, result=result)
        self._step("observe", tool="precheck:" + name, ok=result["ok"])
        return result

    @staticmethod
    def _join(*parts):
        return "\n".join(p for p in parts if p)

    # ---------- one turn ----------

    def handle(self, text):
        """Process one customer message and return the reply."""
        self.last = {"intents": [], "steps": [], "recovered": False, "failed_parse": False, "budget": None,
                     "no_store": False, "fallback": 0, "fast": False}
        self.logger.begin()                  # hold log records until the end of the turn (see logger.py)
        try:
            reply = self._route(text.strip())
            said, shown = ("(memory request)", "(memory request handled)") if self.last["no_store"] else (text, reply)
            self.state["history"] = (self.state["history"] + [[said, shown]])[-20:]
            self._save_state()
            self.logger.log("turn", member=self.member, date=self.today, user=text, reply=reply,
                            intents=[i["name"] for i in self.last["intents"]], fast=self.last["fast"],
                            fallback=self.last["fallback"],
                            state={"pending": (self.state["pending"] or {}).get("name"),
                                   "asking": (self.state["asking"] or {}).get("name"),
                                   "queued": len(self.state["queue"])})
            return reply
        finally:
            self.logger.flush()

    def _route(self, text):
        if INJECTION.search(text):
            self.last["intents"] = [{"name": "out_of_scope", "slots": {}}]
            return SCOPE_MSG
        if OTHER_FACILITY.search(text) and "clubhouse" not in text.lower():
            self.last["intents"] = [{"name": "out_of_scope", "slots": {}}]
            return SCOPE_MSG
        if self.state["pending"]:
            if YES.match(text):
                return self._confirm()
            if NO.match(text):
                self.state["pending"] = None
                return self._join("Okay, I have not changed anything.", self._drain())
            self.state["pending"] = None                  # a new request replaces an unconfirmed one
        elif not self.state["asking"] and (YES.match(text) or NO.match(text)):
            return "There is nothing waiting for your confirmation."
        asking = self.state["asking"]
        if asking:
            if NO.match(text):                             # the customer drops the half-finished request
                self.state["asking"] = None
                return "Okay, I have dropped that request. Nothing was changed."
            filled = self._fill(asking, text)
            if filled:                                     # a bare answer needs no model call
                self.state["asking"] = None
                return self._start([{"name": asking["name"], "slots": {**asking["slots"], **filled}}])
            if len(text.split()) <= 2 and not re.search(r"clubhouse|dues|complaint|book|cancel|remember|forget", text, re.I):
                # one or two unclear words: ask again instead of letting the model guess a new request
                need = schema.missing(asking)
                return ("I did not catch that. Please tell me the " + " and ".join(HINTS[k] for k in need)
                        + ", or say no to drop this request.")
        key = text.lower().strip(" ?.!")
        if self.fast_path and not asking and key in FAST:
            self.last["fast"] = True
            return self._start([{"name": FAST[key], "slots": {}}])
        intents = self._understand(text)
        if intents is None:
            return "Sorry, I could not understand that reliably. Please say it again, one request at a time."
        if asking:
            self.state["asking"] = None
            same = [i for i in intents if i["name"] == asking["name"]]
            if same:
                merged = {"name": asking["name"], "slots": {**asking["slots"], **same[0]["slots"]}}
                intents = [merged] + [i for i in intents if i is not same[0]]
        return self._start(intents)

    def _start(self, intents):
        self.last["intents"] = list(intents)
        self.state["queue"] = list(intents)
        return self._drain()

    def _drain(self):
        """Work through the queued requests until one needs the customer (a confirmation or a missing detail)."""
        out = []
        while self.state["queue"] and not self.state["pending"] and not self.state["asking"]:
            out.append(self._do(self.state["queue"].pop(0)))
            self._save_state()
        return self._join(*out)

    # ---------- understanding ----------

    def _context(self, text):
        """Background lines for the prompt, cut to fit the token budget (priority cutting)."""
        parts = {"memory": [f"{f['key'].replace('_', ' ')}: {f['value']}" for f in self.memory.retrieve(text, k=5)
                            if f["kind"] != "episode"],
                 "history": short_term(self.state["history"], self.strategy, self.window),
                 "state": [f"WAITING FOR: details of {self.state['asking']['name']}"] if self.state["asking"] else []}
        system_tokens = tokens(Path(self.prompt).read_text(encoding="utf-8"))
        parts, report = assemble(parts, INPUT_BUDGET - system_tokens - tokens(text) - 150)
        self.last["budget"] = report
        self.logger.log("budget", **report)
        lines = []
        if parts["memory"]:
            lines += ["SAVED FACTS:"] + parts["memory"]
        if parts["history"]:
            lines += ["RECENT TURNS:"] + parts["history"]
        return "\n".join(lines + parts["state"])

    def _understand(self, text):
        before = len(self.last["steps"])
        context = self._context(text) if self.use_context else ""
        intents = understand(self.llm, text, self.today, self.prompt, self.fewshot, ground=self.ground, context=context)
        calls = len([s for s in self.last["steps"][before:] if s["phase"] == "understand"])
        self.last["recovered"] = intents is not None and calls > 1
        self.last["failed_parse"] = intents is None
        return intents

    @staticmethod
    def _fill(asking, text):
        """Read a short reply that only supplies the missing details. Returns {} if it is anything more."""
        need = schema.missing(asking)
        if need == ["description"] or need == ["category", "description"]:
            return {"description": text.strip()}
        rest, found = text.lower(), {}
        patterns = {"date": r"\d{4}-\d{2}-\d{2}", "slot": "|".join(SLOTS), "booking_id": r"\b\d{1,5}\b"}
        for k in need:
            m = re.search(patterns[k], rest) if k in patterns else None
            if m:
                found[k] = re.sub(r"\D", "", m.group(0)) if k == "booking_id" else m.group(0)
                rest = rest.replace(m.group(0), " ", 1)
        leftover = re.sub(r"\b(on|in|the|for|please|and|it is|its|slot|booking|number|id|no|at)\b|[\s,.!#]", "", rest)
        return found if found and not leftover else {}

    # ---------- doing one request ----------

    def _do(self, intent):
        name, slots = intent["name"], dict(intent["slots"])
        if name == "greeting":
            return f"Hello {self.name}! I can help with the clubhouse, your dues, complaints and what I remember for you."
        if name == "out_of_scope":
            return SCOPE_MSG
        if name == "thanks":
            self.last["no_store"] = True
            return "You are welcome! Tell me if you need anything else."
        if name == "recall":
            self.last["no_store"] = True
            return self.memory.describe()
        if name == "raise_complaint":
            if slots.get("description"):
                inferred = infer_category(slots["description"])              # code rule, not a model guess
                if slots.get("category") not in CATEGORIES or (slots["category"] == "other" and inferred != "other"):
                    slots["category"] = inferred
            if slots.get("description") and slots["description"].lower() not in COMMON:
                self.logger.add_secrets(slots["description"])      # complaint text is personal: keep it out of the log
        need = schema.missing({"name": name, "slots": slots})
        if need:
            self.state["asking"] = {"name": name, "slots": slots}
            text = f"To {name.replace('_', ' ')}, please tell me the " + " and ".join(HINTS[k] for k in need) + "."
            pref = self._preferred_slot()
            return text + (f" I remember you usually prefer {pref}." if "slot" in need and pref else "")
        if name == "remember":
            key, value = normalize_key(slots["key"]), slots["value"].strip()
            if value.lower() not in COMMON:
                self.logger.add_secrets(value)
            self.last["no_store"] = True
            scope = "shared with your household" if self.memory.owner_for(key) == "household" else "private to you"
            return self._ask("remember", {"key": key, "value": value},
                             f"Shall I save '{key.replace('_', ' ')}: {value}' ({scope})? Reply yes or no.")
        if name == "forget":
            self.last["no_store"] = True
            return self._ask("forget", {"target": slots["target"]},
                             f"Shall I permanently forget '{slots['target']}'? Reply yes or no.")
        if name == "check_dues":
            return self._render(name, {}, self._tool("check_dues"))
        if name == "check_availability":
            if slots["date"] < self.today:
                return "I can only check dates from today onwards, " + self.today + ". Which date would you like?"
            r = self._tool("check_availability", date=slots["date"])
            return self._render(name, slots, r) if r["ok"] else self._failure(name, r)
        if name == "book_clubhouse" and self.mode == "react":
            return self._react({"date": slots["date"], "slot": slots["slot"]})
        return self._workflow(name, slots)

    def _preferred_slot(self):
        for f in self.memory.visible():
            if f["key"] == "preferred_slot" and f["value"].lower() in SLOTS:
                return f["value"].lower()
        return None

    def _workflow(self, name, slots):
        """Fixed workflow: build the arguments, check the rules in code, then ask to confirm."""
        if name == "book_clubhouse":
            args = {"date": slots["date"], "slot": slots["slot"]}
        elif name == "cancel_booking":
            args = {"booking_id": int(slots["booking_id"])}
        else:
            args = {"category": slots["category"], "description": slots["description"]}
        pre = self._precheck(name, args)
        return self._propose(name, args) if pre["ok"] else self._failure(name, pre)

    def _ask(self, name, args, question):
        """Remember what we are waiting for, so a restart can continue."""
        self.state["pending"] = {"name": name, "args": args, "question": question, "op_id": uuid.uuid4().hex}
        return question

    def _propose(self, name, args):
        text = ", ".join(f"{k.replace('_', ' ')}: {v}" for k, v in args.items())
        return self._ask(name, args, f"Please confirm: {name.replace('_', ' ')} ({text}). Reply yes or no.")

    # ---------- the ReAct loop ----------

    def _plan(self, goal, obs):
        """Ask the planner model for the next action. Returns an action name, or None if its output is unusable."""
        system = (PROMPTS / "react_planner.txt").read_text(encoding="utf-8")
        user = (f"TODAY: {self.today}\nGOAL: {json.dumps(goal)}\nOBSERVATIONS:\n" + ("\n".join(obs) or "none") + "\nNext step?")
        res = self.llm.chat([{"role": "system", "content": system}, {"role": "user", "content": user}],
                            "react", schema=REACT_SCHEMA)
        try:
            action = schema.extract_json(res["text"])["action"]
            return action if action in ("check_availability", "book_clubhouse", "final") else None
        except (ValueError, KeyError, TypeError):
            return None

    def _react(self, goal):
        """think -> act -> observe -> repeat, for a booking.

        The planner proposes the next action; code validates it. If the proposal is unusable or repeats an
        earlier one, code substitutes the next sensible step (logged as a fallback), so the loop never repeats
        a call. The loop ends with a rule check and a confirmation question, or an honest failure.
        """
        obs, seen, free = [], set(), None
        for _ in range(MAX_STEPS):
            action = self._plan(goal, obs)
            if action is None or action in seen:
                action = "check_availability" if free is None else "book_clubhouse"
                self.last["fallback"] += 1
                self.logger.log("fallback", reason="planner output unusable or repeated", chosen=action)
            if action == "book_clubhouse" and free is None:
                action = "check_availability"                 # always look before booking
            if action in seen or action == "final":
                break
            seen.add(action)
            if action == "check_availability":
                r = self._tool("check_availability", date=goal["date"])
                self._step("observe", tool="check_availability", ok=r["ok"])
                obs.append("check_availability -> " + json.dumps(r))
                if not r["ok"]:
                    return self._failure("check_availability", r)
                free = r["free_slots"]
            else:
                break                                          # the planner chose to book: go to the rule check
        pre = self._precheck("book_clubhouse", goal)
        return self._propose("book_clubhouse", goal) if pre["ok"] else self._failure("book_clubhouse", pre, goal)

    def _alternatives(self, day):
        """Adapt the plan after a taken slot: look for free slots on this day, then the next three days."""
        start = date.fromisoformat(day)
        for i in range(4):
            d = (start + timedelta(days=i)).isoformat()
            r = self._tool("check_availability", date=d)
            self._step("observe", tool="check_availability", ok=r["ok"])
            if r["ok"] and r["free_slots"]:
                return f"Free slots on {d}: {', '.join(r['free_slots'])}."
        return "There are no free slots in the next 4 days."

    # ---------- confirmation and results ----------

    def _confirm(self):
        p, self.state["pending"] = self.state["pending"], None
        name, args = p["name"], p["args"]
        if name == "remember":
            self.last["no_store"] = True
            old = self.memory.save(args["key"], args["value"])
            msg = f"Saved your {args['key'].replace('_', ' ')}." + (" The earlier value is replaced." if old else "")
        elif name == "forget":
            self.last["no_store"] = True
            values, _ = self.memory.forget(args["target"])
            if values:
                low = [v.lower() for v in values]
                self.state["history"] = [h for h in self.state["history"] if not any(v in (h[0] + h[1]).lower() for v in low)]
                self._scrub_family(low)
                msg = f"Done. I removed {len(values)} saved item(s) and cleared related conversation notes."
            else:
                msg = "I found nothing saved that matches, so nothing was removed."
        else:
            try:
                r = self.confirmer.execute(p)
            except sqlite3.Error as e:                        # the database failed: say so, claim nothing
                self.con.rollback()
                r = {"ok": False, "error": "backend", "message": f"the database call failed ({type(e).__name__})."}
            self.logger.log("tool", tool=name, args=args, member=self.member, confirmed=True, result=r)
            self._step("act", tool=name, ok=r["ok"])
            if r["ok"]:
                msg = self._render(name, args, r)
                self.memory.save("past_request", f"{name.replace('_', ' ')} on {self.today}", kind="episode")
            else:
                msg = self._failure(name, r)
        return self._join(msg, self._drain())

    def _scrub_family(self, low):
        """A forgotten value is also removed from the saved notes of the other members of the household."""
        rows = self.con.execute("SELECT s.member_id, s.state FROM sessions s JOIN members m USING(member_id) "
                                "WHERE m.account_id=? AND s.member_id<>?", (self.account, self.member)).fetchall()
        with self.con:
            for member, raw in rows:
                st = json.loads(raw)
                st["history"] = [h for h in st["history"] if not any(v in (h[0] + h[1]).lower() for v in low)]
                if any(v in json.dumps([st["pending"], st["asking"], st["queue"]]).lower() for v in low):
                    st.update(pending=None, asking=None, queue=[])
                self.con.execute("UPDATE sessions SET state=? WHERE member_id=?", (json.dumps(st), member))

    def _failure(self, name, result, goal=None):
        """An honest failure message. Alternatives are offered only by the ReAct loop (goal given)."""
        reason = ERRORS.get(result.get("error")) or result.get("message") or "something went wrong."
        text = f"I could not {name.replace('_', ' ')}: {reason}"
        if result.get("error") == "slot_taken" and goal:
            text += " " + self._alternatives(goal["date"])
        return text + " Nothing was changed."

    @staticmethod
    def _render(name, args, r):
        """Write the reply from the tool result (never from the model's words)."""
        if name == "check_dues":
            return f"Household dues: Rs {r['amount']}, due on {r['due_date']}."
        if name == "check_availability":
            return f"Free slots on {args['date']}: {', '.join(r['free_slots']) or 'none'}."
        again = " (This was already done earlier, so I did not repeat it.)" if r.get("replayed") else ""
        if name == "book_clubhouse":
            return f"Booked: #{r['booking_id']} clubhouse on {args['date']}, {args['slot']}.{again}"
        if name == "cancel_booking":
            return f"Cancelled booking #{args['booking_id']}.{again}"
        if name == "raise_complaint":
            return f"Complaint #{r['complaint_id']} ({args['category']}) is registered.{again}"
        return "Done."
