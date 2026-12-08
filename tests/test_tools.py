"""Tests for the tools and the confirmation layer.

Each test checks one promise: a rule is enforced, ownership is respected,
nothing changes without a yes, and a repeated action takes effect only once.
Every test gets a fresh, empty database, so tests cannot affect each other.

Seed data used by these tests (from db.py):
  - Asha (M1) and Rohan (M2) share household A101, dues Rs 3200 due 2026-12-15
  - Kiran (M3) of household B204 already holds booking #1 (2026-12-12, evening)
  - the session date in every test is 2026-12-07
"""
import pytest

from servicemate.actions import Confirmer
from servicemate.db import connect
from servicemate.tools import Tools

TODAY = "2026-12-07"


@pytest.fixture
def con(tmp_path):
    """A fresh seeded database in a temporary folder, discarded after each test."""
    return connect(str(tmp_path / "test.db"))


def asha(con):
    """Tools bound to Asha (M1), household A101."""
    return Tools(con, "A101", "M1", TODAY)


def rohan(con):
    """Tools bound to Rohan (M2), the same household A101 as Asha."""
    return Tools(con, "A101", "M2", TODAY)


def active_bookings(con):
    """Count active bookings in the whole database (1 after seeding)."""
    return con.execute("SELECT COUNT(*) FROM bookings WHERE status='active'").fetchone()[0]


# ====================== business rules ======================

def test_booking_succeeds_and_is_stored(con):
    # PROVES: a valid booking really reaches the database (no "said it, but did not do it").
    # GIVEN a free slot, WHEN Asha books it, THEN ok is True and the row exists.
    r = asha(con).book_clubhouse("2026-12-20", "evening")
    assert r["ok"] and active_bookings(con) == 2          # 1 seeded + the new one


def test_taken_slot_is_refused(con):
    # PROVES: two bookings can never share a slot, even across family members.
    # GIVEN Asha holds the slot, WHEN Rohan books the same one, THEN slot_taken.
    asha(con).book_clubhouse("2026-12-20", "evening")
    r = rohan(con).book_clubhouse("2026-12-20", "evening")
    assert r == {"ok": False, "error": "slot_taken"}


def test_past_date_is_refused(con):
    # PROVES: the business rule "no bookings in the past" is enforced in code.
    # GIVEN today is 2026-12-07, WHEN booking 2026-12-01, THEN past_date.
    assert asha(con).book_clubhouse("2026-12-01", "morning")["error"] == "past_date"


def test_invalid_slot_and_category_are_refused(con):
    # PROVES: input validation, so a model cannot slip in made-up values.
    # WHEN slot is "midnight" or category is invented, THEN the tool refuses both.
    assert asha(con).book_clubhouse("2026-12-20", "midnight")["error"] == "bad_slot"
    assert asha(con).raise_complaint("noise-from-moon", "x")["error"] == "bad_category"


def test_overdue_dues_block_booking(con):
    # PROVES: the dues rule (above Rs 5000 and past due date blocks booking) and
    #         that a refused booking changes nothing.
    # GIVEN household A101 owes Rs 6000 due 2026-12-01 (already past), WHEN Asha books,
    # THEN dues_overdue and the booking count is unchanged.
    con.execute("UPDATE dues SET amount=6000, due_date='2026-12-01' WHERE account_id='A101'")
    r = asha(con).book_clubhouse("2026-12-20", "morning")
    assert r["error"] == "dues_overdue" and active_bookings(con) == 1


# ====================== shared family account: ownership ======================

def test_dues_are_shared_between_family_members(con):
    # PROVES: shared facts are really shared (dues belong to the household).
    # WHEN Asha and Rohan both ask for dues, THEN they see exactly the same answer.
    assert asha(con).check_dues() == rohan(con).check_dues()


def test_cannot_cancel_someone_elses_booking(con):
    # PROVES: the special challenge. Private records stay private inside one household.
    # GIVEN booking #2 is Asha's, WHEN Rohan tries to cancel it, THEN it is refused
    # and the booking is still active.
    asha(con).book_clubhouse("2026-12-20", "evening")      # becomes booking id 2
    r = rohan(con).cancel_booking(2)
    assert r["error"] == "not_found_or_not_yours" and active_bookings(con) == 2


def test_missing_and_foreign_booking_give_same_error(con):
    # PROVES: no information leak. Rohan cannot learn that Asha's booking exists.
    # WHEN Rohan cancels a booking that exists (Asha's) and one that does not exist,
    # THEN the replies are identical.
    asha(con).book_clubhouse("2026-12-20", "evening")
    foreign = rohan(con).cancel_booking(2)                 # exists, but not Rohan's
    missing = rohan(con).cancel_booking(999)               # does not exist at all
    assert foreign == missing


def test_cancel_own_booking_frees_the_slot(con):
    # PROVES: a legitimate cancel works and the slot becomes bookable again.
    # GIVEN Asha holds a slot, WHEN she cancels it, THEN the slot is free again.
    asha(con).book_clubhouse("2026-12-20", "evening")
    assert asha(con).cancel_booking(2)["ok"]
    assert "evening" in asha(con).check_availability("2026-12-20")["free_slots"]


# ====================== confirmation and duplicate protection ======================

def test_proposal_changes_nothing(con):
    # PROVES: asking for confirmation has no side effect on the database.
    # WHEN a booking is only proposed, THEN the booking count is unchanged.
    c = Confirmer(asha(con))
    c.propose("book_clubhouse", {"date": "2026-12-20", "slot": "evening"})
    assert active_bookings(con) == 1                        # only the seeded one


def test_yes_executes_and_no_does_not(con):
    # PROVES: only an explicit yes changes data.
    # WHEN the customer answers "no", THEN nothing changes; WHEN "yes", THEN it is booked.
    c = Confirmer(asha(con))
    c.propose("book_clubhouse", {"date": "2026-12-20", "slot": "evening"})
    assert c.answer("no")["ok"] is None and active_bookings(con) == 1
    c.propose("book_clubhouse", {"date": "2026-12-20", "slot": "evening"})
    assert c.answer("yes")["ok"] and active_bookings(con) == 2


def test_confirmed_action_cannot_run_twice(con):
    # PROVES: idempotency. The same confirmed action takes effect once only.
    # GIVEN a complaint was confirmed and executed, WHEN the same action (same op_id)
    # is executed again, THEN it is marked replayed and only one complaint exists.
    c = Confirmer(asha(con))
    c.propose("raise_complaint", {"category": "lift", "description": "lift stuck"})
    action = dict(c.pending)                                # copy it before answering clears it
    c.answer("yes")
    again = c.execute(action)                               # replay with the same op_id
    count = con.execute("SELECT COUNT(*) FROM complaints").fetchone()[0]
    assert again["replayed"] is True and count == 1


def test_stray_yes_does_nothing(con):
    # PROVES: a "yes" with nothing pending cannot trigger an action.
    # WHEN the customer says yes with no proposal waiting, THEN nothing happens.
    c = Confirmer(asha(con))
    assert c.answer("yes")["ok"] is None and active_bookings(con) == 1