"""Database layer: creates the SQLite tables and fills them with synthetic data.

Ownership design (the heart of the shared family account challenge):
  - dues         -> keyed by account_id only  => shared by the whole household
  - bookings     -> store member_id           => private to the person who made them
  - complaints   -> store member_id           => private to the person who raised them
  - facts        -> owner is 'household' (shared) or a member_id (private)
  - sessions     -> one saved conversation state per member (survives restarts)
"""
import sqlite3
from pathlib import Path


def connect(path="data/society.db"):
    """Open the database, create missing tables, and seed fake data on first run.

    Returns a connection whose rows can be read by column name (row["amount"]).
    Safe to call repeatedly: tables are only created if they do not exist,
    and seed data is inserted only when the members table is empty.
    """
    Path(path).parent.mkdir(parents=True, exist_ok=True)   # make data/ if missing
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row                          # read columns by name
    con.executescript("""
    CREATE TABLE IF NOT EXISTS members(
        member_id TEXT PRIMARY KEY, account_id TEXT, name TEXT);
    CREATE TABLE IF NOT EXISTS dues(
        account_id TEXT PRIMARY KEY, amount INTEGER, due_date TEXT);
    CREATE TABLE IF NOT EXISTS bookings(
        id INTEGER PRIMARY KEY, account_id TEXT, member_id TEXT,
        date TEXT, slot TEXT, status TEXT DEFAULT 'active');
    CREATE TABLE IF NOT EXISTS complaints(
        id INTEGER PRIMARY KEY, account_id TEXT, member_id TEXT,
        category TEXT, description TEXT, status TEXT DEFAULT 'open');
    CREATE TABLE IF NOT EXISTS operations(op_id TEXT PRIMARY KEY, result TEXT);
    CREATE TABLE IF NOT EXISTS facts(
        id INTEGER PRIMARY KEY, account_id TEXT, owner TEXT, key TEXT,
        value TEXT, kind TEXT, updated TEXT);
    CREATE TABLE IF NOT EXISTS sessions(member_id TEXT PRIMARY KEY, state TEXT);
    """)
    # operations: remembers every confirmed action by its unique id,
    # so the same action can never be applied twice (idempotency).

    if not con.execute("SELECT 1 FROM members").fetchone():   # first run only
        # Synthetic people: Asha (M1) and Rohan (M2) share flat A101; Kiran is a different flat;
        # Meera (M4) lives in a flat with long-overdue dues, used to test the dues rule.
        con.executemany("INSERT INTO members VALUES(?,?,?)",
            [("M1", "A101", "Asha"), ("M2", "A101", "Rohan"),
             ("M3", "B204", "Kiran"), ("M4", "C302", "Meera")])
        con.executemany("INSERT INTO dues VALUES(?,?,?)",
            [("A101", 3200, "2026-12-15"), ("B204", 0, "2026-12-15"), ("C302", 12500, "2026-10-15")])
        # One existing booking by Kiran, so slot-taken and ownership tests have data.
        con.execute("INSERT INTO bookings(account_id,member_id,date,slot) "
                    "VALUES('B204','M3','2026-12-12','evening')")
        con.commit()
    return con
