import sqlite3
from pathlib import Path

def connect(path="data/society.db"):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row          # lets us read columns by name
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
    CREATE TABLE IF NOT EXISTS operations(
        op_id TEXT PRIMARY KEY, result TEXT);
    """)
    if not con.execute("SELECT 1 FROM members").fetchone():   # fill with fake data once
        con.executemany("INSERT INTO members VALUES(?,?,?)",
            [("M1", "A101", "Asha"), ("M2", "A101", "Rohan"), ("M3", "B204", "Kiran")])
        con.executemany("INSERT INTO dues VALUES(?,?,?)",
            [("A101", 3200, "2026-12-15"), ("B204", 0, "2026-12-15")])
        con.execute("INSERT INTO bookings(account_id,member_id,date,slot) "
                    "VALUES('B204','M3','2026-12-12','evening')")
        con.commit()
    return con