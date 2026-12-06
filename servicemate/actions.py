import json, uuid

class Confirmer:
    def __init__(self, tools):
        self.tools = tools
        self.pending = None            # the one action waiting for yes/no

    def propose(self, name, args):
        self.pending = {"name": name, "args": args, "op_id": uuid.uuid4().hex}
        return f"Please confirm: {name} {args}. Reply yes or no."

    def answer(self, text):
        p, self.pending = self.pending, None
        if not p:
            return {"ok": None, "message": "Nothing is waiting for confirmation."}
        if text.strip().lower() not in ("yes", "y"):
            return {"ok": None, "message": "Okay, nothing was changed."}
        return self.execute(p)

    def execute(self, p):
        con = self.tools.con
        done = con.execute("SELECT result FROM operations WHERE op_id=?", (p["op_id"],)).fetchone()
        if done:                                   # already done: replay, don't repeat
            return {**json.loads(done[0]), "replayed": True}
        result = getattr(self.tools, p["name"])(**p["args"])
        if result["ok"]:
            con.execute("INSERT INTO operations VALUES(?,?)", (p["op_id"], json.dumps(result)))
            con.commit()
        return result