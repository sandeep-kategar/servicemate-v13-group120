SLOTS = ["morning", "afternoon", "evening"]
CATEGORIES = ["plumbing", "electrical", "lift", "security", "cleaning", "other"]

class Tools:
    def __init__(self, con, account_id, member_id, today):
        self.con = con
        self.account = account_id      # which household is talking
        self.member = member_id        # which person is talking
        self.today = today             # session date, "YYYY-MM-DD"

    # ---------- read tools (change nothing) ----------
    def check_availability(self, date):
        rows = self.con.execute(
            "SELECT slot FROM bookings WHERE date=? AND status='active'", (date,))
        taken = {r["slot"] for r in rows}
        return {"ok": True, "free_slots": [s for s in SLOTS if s not in taken]}

    def check_dues(self):
        r = self.con.execute(
            "SELECT amount, due_date FROM dues WHERE account_id=?", (self.account,)).fetchone()
        return {"ok": True, "amount": r["amount"], "due_date": r["due_date"]}

    # ---------- write tools (change data) ----------
    def book_clubhouse(self, date, slot):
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
        row = self.con.execute(
            "SELECT 1 FROM bookings WHERE id=? AND member_id=? AND status='active'",
            (booking_id, self.member)).fetchone()
        if not row:   # same answer whether it doesn't exist or belongs to someone else
            return {"ok": False, "error": "not_found_or_not_yours"}
        self.con.execute("UPDATE bookings SET status='cancelled' WHERE id=?", (booking_id,))
        self.con.commit()
        return {"ok": True}

    def raise_complaint(self, category, description):
        if category not in CATEGORIES:
            return {"ok": False, "error": "bad_category"}
        cur = self.con.execute(
            "INSERT INTO complaints(account_id, member_id, category, description) VALUES(?,?,?,?)",
            (self.account, self.member, category, description))
        self.con.commit()
        return {"ok": True, "complaint_id": cur.lastrowid}