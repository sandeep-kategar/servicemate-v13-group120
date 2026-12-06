"""Tools: the only code allowed to read or change the society data.

Every tool follows the same three steps:
  1. validate the inputs
  2. apply business rules
  3. touch the database, then return {"ok": True/False, ...}
A failure always returns an error code, so the bot can report it honestly
and never claim a success that did not happen.
"""

SLOTS = ["morning", "afternoon", "evening"]                       # allowed clubhouse slots
CATEGORIES = ["plumbing", "electrical", "lift", "security", "cleaning", "other"]  # allowed complaint types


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

    # ---------- write tools: change data ----------
    # These must only run after the customer has confirmed (see actions.py).

    def book_clubhouse(self, date, slot):
        """Book the clubhouse for the current member.

        Rules, checked in this order:
          bad_slot     - slot must be morning, afternoon or evening
          past_date    - cannot book a date before today
          dues_overdue - blocked if dues are above Rs 5000 and past their due date
          slot_taken   - the slot must be free
        Only if all pass is a row inserted, stamped with this member's id.
        """
        if slot not in SLOTS:
            return {"ok": False, "error": "bad_slot"}
        if date < self.today:
            return {"ok": False, "error": "past_date"}
        dues = self.check_dues()
        if dues["amount"] > 5000 and dues["due_date"] < self.today:
            return {"ok": False, "error": "dues_overdue"}
        if slot not in self.check_availability(date)["free_slots"]:
            return {"ok": False, "error": "slot_taken"}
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
        row = self.con.execute(
            "SELECT 1 FROM bookings WHERE id=? AND member_id=? AND status='active'",
            (booking_id, self.member)).fetchone()
        if not row:
            return {"ok": False, "error": "not_found_or_not_yours"}
        self.con.execute("UPDATE bookings SET status='cancelled' WHERE id=?", (booking_id,))
        self.con.commit()
        return {"ok": True}

    def raise_complaint(self, category, description):
        """Register a complaint under the current member's name.

        The category must be one of CATEGORIES, so the LLM cannot invent one.
        Complaints are private: they store member_id.
        """
        if category not in CATEGORIES:
            return {"ok": False, "error": "bad_category"}
        cur = self.con.execute(
            "INSERT INTO complaints(account_id, member_id, category, description) VALUES(?,?,?,?)",
            (self.account, self.member, category, description))
        self.con.commit()
        return {"ok": True, "complaint_id": cur.lastrowid}