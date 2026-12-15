"""Operator controls and incident timelines. Callers hold the fleet DB lock."""

from .common import event

TTL = 600
WEEK = 7 * 86400


class Conflict(ValueError):
    """The incident changed after the operator loaded the page."""


class Journal:
    def __init__(self, db, clock):
        self.db, self.clock = db, clock
        db.executescript("""
            CREATE TABLE IF NOT EXISTS windows (
                service TEXT PRIMARY KEY, until REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS incidents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                service TEXT NOT NULL, action TEXT NOT NULL, started REAL NOT NULL,
                state TEXT NOT NULL, changed REAL NOT NULL, boot TEXT, expires REAL,
                UNIQUE(service, action, started)
            );
            CREATE TABLE IF NOT EXISTS timeline (
                id INTEGER PRIMARY KEY, ticket INTEGER NOT NULL, at REAL NOT NULL, step TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS by_ticket ON timeline(ticket, id);
        """)
        with db:
            # A listener restart breaks continuity of local observations.
            self.invalidate("interrupted")
            self.cleanup()

    def cleanup(self):
        cutoff = self.clock() - WEEK
        self.db.execute("DELETE FROM incidents WHERE changed < ?", (cutoff,))
        self.db.execute("DELETE FROM timeline WHERE ticket NOT IN (SELECT id FROM incidents)")
        self.db.execute("DELETE FROM windows WHERE until <= ?", (self.clock(),))

    def ticket(self, number):
        return self.db.execute("SELECT * FROM incidents WHERE id=?", (number,)).fetchone()

    def lookup(self, name, action, start):
        return self.db.execute(
            "SELECT * FROM incidents WHERE service=? AND action=? AND started=?",
            (name, action, start),
        ).fetchone()

    def update(self, number, state):
        now = self.clock()
        self.db.execute("UPDATE incidents SET state=?,changed=? WHERE id=?", (state, now, number))
        self.db.execute("INSERT INTO timeline(ticket,at,step) VALUES (?,?,?)", (number, now, state))
        event("incident", ticket=number, state=state)

    def record(self, name, action, start, state, boot=None):
        now = self.clock()
        row = self.lookup(name, action, start)
        if not row:
            if state == "duplicate":
                return
            expires = now + TTL if state == "waiting" else None
            number = self.db.execute(
                "INSERT INTO incidents(service,action,started,state,changed,boot,expires) "
                "VALUES (?,?,?,?,?,?,?)", (name, action, start, state, now, boot, expires)
            ).lastrowid
        else:
            number = row["id"]
            if state == row["state"] or state in ("retry", "duplicate"):
                return
            # Terminal operator decisions survive delayed or repeated notifications.
            if row["state"] in ("denied", "expired", "cancelled", "interrupted", "verified",
                                "timeout", "resolved", "cleared"):
                return
            if state == "resolved" and row["state"] in ("requested", "uncertain", "approved", "dispatching") and name != "demo":
                return
            if state == "waiting" and not row["expires"]:
                self.db.execute("UPDATE incidents SET boot=?,expires=? WHERE id=?",
                                (boot, now + TTL, number))
        self.update(number, state)

    def invalidate(self, state, name=None):
        rows = self.db.execute(
            "SELECT id FROM incidents WHERE state='waiting' AND (? IS NULL OR service=?)",
            (name, name),
        ).fetchall()
        for row in rows:
            self.update(row["id"], state)

    def expire(self):
        for row in self.db.execute(
            "SELECT id FROM incidents WHERE state='waiting' AND expires<=?", (self.clock(),)
        ).fetchall():
            self.update(row["id"], "expired")

    def until(self, name):
        row = self.db.execute("SELECT until FROM windows WHERE service=? AND until>?",
                              (name, self.clock())).fetchone()
        return row[0] if row else None

    def maintenance(self, name, minutes):
        if type(minutes) is not int or minutes not in (0, 15, 30, 60, 120):
            raise ValueError("Unsupported window")
        now = self.clock()
        self.db.execute("INSERT OR REPLACE INTO windows VALUES (?,?)", (name, now + 60 * minutes))
        self.invalidate("cancelled", name)
        self.record(name, "maintenance", now, f"paused_{minutes}m" if minutes else "resumed")

    def snapshot(self):
        self.expire()
        cases = []
        for row in self.db.execute(
            "SELECT id,service,action,started,state,changed,expires FROM incidents "
            "WHERE changed>=? ORDER BY (state='waiting') DESC, changed DESC, id DESC LIMIT 100",
            (self.clock() - WEEK,),
        ):
            events = self.db.execute("SELECT at,step FROM timeline WHERE ticket=? ORDER BY id",
                                     (row["id"],))
            cases.append({**dict(row), "events": [dict(e) for e in events]})
        return cases
