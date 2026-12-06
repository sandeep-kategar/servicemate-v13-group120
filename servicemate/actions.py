"""Confirmation and duplicate protection for any action that changes data.

Flow:  propose()  ->  customer replies  ->  answer()  ->  execute()
Nothing is changed until the customer says yes, and a confirmed action
can only take effect once, however many times it is attempted.
"""
import json
import uuid


class Confirmer:
    def __init__(self, tools):
        """Wrap a Tools object. 'pending' holds the single action awaiting yes/no."""
        self.tools = tools
        self.pending = None

    def propose(self, name, args):
        """Remember a planned change and ask the customer to confirm it.

        Changes nothing in the database. Each proposal gets a unique op_id,
        which later identifies this exact action for duplicate protection.
        """
        self.pending = {"name": name, "args": args, "op_id": uuid.uuid4().hex}
        return f"Please confirm: {name} {args}. Reply yes or no."

    def answer(self, text):
        """Handle the customer's reply to a pending confirmation.

        'yes' / 'y' runs the action; anything else cancels it with no change.
        The pending action is cleared either way, so an old proposal can never
        be confirmed by a later, unrelated 'yes'.
        """
        p, self.pending = self.pending, None
        if not p:
            return {"ok": None, "message": "Nothing is waiting for confirmation."}
        if text.strip().lower() not in ("yes", "y"):
            return {"ok": None, "message": "Okay, nothing was changed."}
        return self.execute(p)

    def execute(self, p):
        """Run a confirmed action exactly once (idempotency).

        If this op_id is already in the operations table, return the saved
        result with replayed=True and do NOT repeat the change. Otherwise run
        the tool and, on success, record the op_id.
        Known limitation: the change and the record are committed separately,
        so a crash between them could allow a repeat. A stronger version would
        use one database transaction.
        """
        con = self.tools.con
        done = con.execute("SELECT result FROM operations WHERE op_id=?", (p["op_id"],)).fetchone()
        if done:
            return {**json.loads(done[0]), "replayed": True}
        result = getattr(self.tools, p["name"])(**p["args"])
        if result["ok"]:
            con.execute("INSERT INTO operations VALUES(?,?)", (p["op_id"], json.dumps(result)))
            con.commit()
        return result