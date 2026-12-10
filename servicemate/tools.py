"""Tools: the only code allowed to read or change the society data.

Every tool follows the same three steps:
  1. validate the inputs
  2. apply business rules
  3. touch the database, then return {"ok": True/False, ...}
A failure always returns an error code, so the bot can report it honestly
and never claim a success that did not happen.
"""
from datetime import date as _date

SLOTS = ["morning", "afternoon", "evening"]                       # allowed clubhouse slots
CATEGORIES = ["plumbing", "electrical", "lift", "security", "cleaning", "other"]  # allowed complaint types
DUES_LIMIT = 5000      # overdue dues above this amount (Rs) block new bookings
MAX_ACTIVE = 3         # upcoming bookings one household may hold at the same time


def valid_date(text):
    """True if text is a real calendar date written as YYYY-MM-DD."""
    try:
        _date.fromisoformat(str(text))
        return True
    except ValueError:
        return False


class Tools:
    def __init__(self, con, account_id, member_id, today):
        """Bind the tools to one customer for one session.

        account_id: the household (shared facts, such as dues)
        member_id:  the person (private facts, such as their bookings)
        today:      the session date as "YYYY-MM-DD", used by date rules
        """
        self.con = con
        self.account = account_id
        self.member = member_id
        self.today = today

    # ---------- read tools: change nothing ----------

    def check_availability(self, date):
        """Return the clubhouse slots still free on the given date.

        A slot is taken if an active booking exists for it. Cancelled bookings
        free the slot again. Bookings are visible to everyone for this purpose,
        but no personal details are returned.
        """
        if not valid_date(date):
            return {"ok": False, "error": "bad_date"}
        rows = self.con.execute(
            "SELECT slot FROM bookings WHERE date=? AND status='active'", (date,))
        taken = {r["slot"] for r in rows}
        return {"ok": True, "free_slots": [s for s in SLOTS if s not in taken]}

    def check_dues(self):
        """Return the household's maintenance dues.

        Looked up by account_id only, so Asha and Rohan always see the same
        figure: dues are shared, not personal.
        """
        r = self.con.execute(
            "SELECT amount, due_date FROM dues WHERE account_id=?", (self.account,)).fetchone()
        return {"ok": True, "amount": r["amount"], "due_date": r["due_date"]}

    # ---------- rule check: changes nothing ----------

    def precheck(self, name, args):
        """Check every business rule for a change WITHOUT making it.

        The conversation manager calls this before asking the customer to confirm,
        so the bot never asks "shall I book it?" for something that is going to be refused.
        The write tools call it again, so the rules are always enforced at the moment of change.
        Returns {"ok": True} or {"ok": False, "error": code}.
        """
        if name == "book_clubhouse":
            date, slot = args.get("date"), args.get("slot")
            if not valid_date(date):
                return {"ok": False, "error": "bad_date"}
            if slot not in SLOTS:
                return {"ok": False, "error": "bad_slot"}
            if date < self.today:
                return {"ok": False, "error": "past_date"}
            dues = self.check_dues()
            if dues["amount"] > DUES_LIMIT and dues["due_date"] < self.today:
                return {"ok": False, "error": "dues_overdue"}
            upcoming = self.con.execute(
                "SELECT COUNT(*) FROM bookings WHERE account_id=? AND status='active' AND date>=?",
                (self.account, self.today)).fetchone()[0]
            if upcoming >= MAX_ACTIVE:
                return {"ok": False, "error": "limit"}
            if slot not in self.check_availability(date)["free_slots"]:
                return {"ok": False, "error": "slot_taken"}
        elif name == "cancel_booking":
            row = self.con.execute(
                "SELECT 1 FROM bookings WHERE id=? AND member_id=? AND status='active'",
                (args.get("booking_id"), self.member)).fetchone()
            if not row:   # same answer for "missing" and "not yours": nothing leaks
                return {"ok": False, "error": "not_found_or_not_yours"}
        elif name == "raise_complaint":
            if args.get("category") not in CATEGORIES:
                return {"ok": False, "error": "bad_category"}
        return {"ok": True}

    # ---------- write tools: change data ----------
    # These must only run after the customer has confirmed (see actions.py).

    def book_clubhouse(self, date, slot):
        """Book the clubhouse for the current member.

        Rules (see precheck): valid date, valid slot, not in the past, dues not badly overdue,
        household under the booking limit, and the slot must be free.
        Only if all pass is a row inserted, stamped with this member's id.
        """
        check = self.precheck("book_clubhouse", {"date": date, "slot": slot})
        if not check["ok"]:
            return check
        cur = self.con.execute(
            "INSERT INTO bookings(account_id, member_id, date, slot) VALUES(?,?,?,?)",
            (self.account, self.member, date, slot))
        self.con.commit()
        return {"ok": True, "booking_id": cur.lastrowid}

    def cancel_booking(self, booking_id):
        """Cancel one of the current member's own active bookings.

        The lookup includes member_id, so a family member cannot cancel
        someone else's booking. A missing booking and another person's booking
        give the same error, so the reply never reveals that a record exists.
        """
        check = self.precheck("cancel_booking", {"booking_id": booking_id})
        if not check["ok"]:
            return check
        self.con.execute("UPDATE bookings SET status='cancelled' WHERE id=?", (booking_id,))
        self.con.commit()
        return {"ok": True}

    def raise_complaint(self, category, description):
        """Register a complaint under the current member's name.

        The category must be one of CATEGORIES, so the LLM cannot invent one.
        Complaints are private: they store member_id.
        """
        check = self.precheck("raise_complaint", {"category": category})
        if not check["ok"]:
            return check
        cur = self.con.execute(
            "INSERT INTO complaints(account_id, member_id, category, description) VALUES(?,?,?,?)",
            (self.account, self.member, category, description))
        self.con.commit()
        return {"ok": True, "complaint_id": cur.lastrowid}
