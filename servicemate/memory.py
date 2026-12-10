"""Long-term memory with two scopes: shared (household) and private (one member).

Design:
  - One row per (owner, key): saving a changed fact REPLACES the old value.
  - 'household' facts (parking, vehicle, pet...) are visible to everyone in the flat.
  - Everything else belongs to the member who said it and is invisible to family members.
  - Episodes (what the customer did earlier) are always private and are appended, not replaced.
  - Every read goes through visible(), which filters by account AND by owner, so a query
    can never return another person's private fact or another household's data.
"""
import re
from datetime import date

SHARED_KEYS = {"parking_slot", "vehicle", "pet", "alternate_address", "household_plan",
               "gate_instruction", "flat_address", "plan"}
STOP = {"my", "the", "about", "me", "our", "a", "an", "please", "all", "to", "of", "is", "that", "it"}


def words(text):
    """Lower-case word set of a text, treating underscores as spaces."""
    return set(re.findall(r"[a-z0-9]+", text.lower().replace("_", " ")))


def normalize_key(key):
    """'Parking slot' -> 'parking_slot'."""
    return re.sub(r"\W+", "_", key.lower()).strip("_")


class Memory:
    def __init__(self, con, account_id, member_id, today):
        self.con, self.account, self.member, self.today = con, account_id, member_id, today

    def owner_for(self, key):
        """Shared keys belong to the household; everything else to this member."""
        return "household" if key in SHARED_KEYS else self.member

    def save(self, key, value, kind="preference"):
        """Store a fact. A changed fact replaces the old one. Returns the old value (or None)."""
        owner = self.member if kind == "episode" else self.owner_for(key)
        old = None
        with self.con:
            if kind != "episode":
                row = self.con.execute("SELECT value FROM facts WHERE account_id=? AND owner=? AND key=?",
                                       (self.account, owner, key)).fetchone()
                old = row["value"] if row else None
                self.con.execute("DELETE FROM facts WHERE account_id=? AND owner=? AND key=?",
                                 (self.account, owner, key))
            self.con.execute("INSERT INTO facts(account_id,owner,key,value,kind,updated) VALUES(?,?,?,?,?,?)",
                             (self.account, owner, key, value, kind, self.today))
        return old

    def visible(self):
        """Only household facts of this account and this member's own facts. Nothing else is ever read."""
        rows = self.con.execute(
            "SELECT * FROM facts WHERE account_id=? AND owner IN ('household', ?) ORDER BY id",
            (self.account, self.member))
        return [dict(r) for r in rows]

    def retrieve(self, query, k=5, method="hybrid"):
        """Return the k facts most useful for this query, best first.

        hybrid  = 2 x word overlap with the query + 0.5 x recency (30-day half-life) + a kind weight
        recency = newest first (the alternative we compare against)
        """
        q = words(query)
        scored = []
        for f in self.visible():
            age = (date.fromisoformat(self.today) - date.fromisoformat(f["updated"])).days
            recency = 0.5 ** (max(age, 0) / 30)
            overlap = len(q & words(f["key"] + " " + f["value"])) / (len(q) or 1)
            weight = 0.1 if f["kind"] == "episode" else 0.3
            score = recency if method == "recency" else 2.0 * overlap + 0.5 * recency + weight
            scored.append((score, f["id"], f))
        return [f for _, _, f in sorted(scored, key=lambda x: (-x[0], -x[1]))[:k]]

    def forget(self, target):
        """Delete every visible fact matching the target, plus episodes that quote its value.

        Returns (removed values, removed keys). Matching: all words of the target appear in the fact.
        """
        t = words(target) - STOP
        if not t:
            return [], []
        hits = [f for f in self.visible() if t <= words(f["key"] + " " + f["value"])]
        values = [f["value"] for f in hits]
        extra = [f for f in self.visible() if f["kind"] == "episode"
                 and any(v.lower() in f["value"].lower() for v in values)]
        with self.con:
            for f in hits + extra:
                self.con.execute("DELETE FROM facts WHERE id=?", (f["id"],))
        return values, sorted({f["key"] for f in hits})

    def describe(self):
        """Truthful answer to 'what do you remember about me?', built from the database, not the model."""
        facts = self.visible()
        if not facts:
            return "I have no saved facts about you or your household."
        lines = []
        for f in [x for x in facts if x["kind"] != "episode"]:
            lines.append(f"- [{'shared' if f['owner'] == 'household' else 'private'}] "
                         f"{f['key'].replace('_', ' ')}: {f['value']} (saved {f['updated']})")
        for f in [x for x in facts if x["kind"] == "episode"][-3:]:
            lines.append(f"- [private] earlier: {f['value']}")
        return "This is everything I have saved that you can see:\n" + "\n".join(lines)
