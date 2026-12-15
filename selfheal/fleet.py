"""Bounded, opt-in recovery of independent Compose services."""

import argparse
import json
import re
import socket
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

from .common import event
from .journal import Conflict, Journal
from .onboard import validate

INTERVAL = 3
HOLD = 20
VERIFY_TIMEOUT = 75
COOLDOWN = 90
WINDOW = 900
BUDGET = 2
RETENTION = 7 * 86400
UNKNOWN = (-1, "", False)


def exchange(endpoint, expected_boot=None):
    """Only the local configuration determines the socket path."""
    command = "check" if expected_boot is None else "restart " + expected_boot
    try:
        with socket.socket(socket.AF_UNIX) as sock:
            sock.settimeout(2)
            sock.connect(str(endpoint))
            sock.sendall((command + "\n").encode())
            with sock.makefile("rb") as stream:
                data = json.loads(stream.readline(256))
        health, boot, accepted = data["health"], data["boot"], data["accepted"]
        if type(health) is not int or health not in (-1, 0, 1):
            return UNKNOWN
        if not re.fullmatch(r"[a-f0-9]{32}", boot) or type(accepted) is not bool:
            return UNKNOWN
        return health, boot, accepted
    except (OSError, ValueError, KeyError, TypeError):
        return UNKNOWN


class Fleet:
    """One monitor thread per configured service. Never hold the DB lock during I/O."""

    def __init__(self, path, registry, mode, clock=time.time, transport=exchange):
        self.registry = validate(registry)
        self.active = mode == "active"
        self.clock = clock
        self.transport = transport
        self.lock = threading.RLock()
        self.slots = {name: threading.Lock() for name in registry}
        self.samples = {}
        self.successes = {}
        self.decisions = {}
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.journal = Journal(self.db, clock)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS recoveries (
                service TEXT NOT NULL, incident REAL NOT NULL, attempted REAL NOT NULL,
                prior_boot TEXT NOT NULL, result TEXT NOT NULL, finished REAL,
                PRIMARY KEY (service, incident)
            );
            CREATE INDEX IF NOT EXISTS by_time ON recoveries(service, attempted DESC);
        """)
        with self.db:
            self.db.execute("DELETE FROM recoveries WHERE attempted < ?", (clock() - RETENTION,))

    def start(self):
        for name in self.registry:
            threading.Thread(target=self._monitor, args=(name,), daemon=True).start()

    def _monitor(self, name):
        while True:
            try:
                self.sample(name)
            except sqlite3.Error:
                event("service_state_error", service=name)
            time.sleep(INTERVAL)

    def _pending(self, name):
        return self.db.execute(
            "SELECT * FROM recoveries WHERE service=? AND result='verifying' LIMIT 1", (name,)
        ).fetchone()

    def _finish(self, name, incident, result, now):
        self.db.execute(
            "UPDATE recoveries SET result=?, finished=? WHERE service=? AND incident=?",
            (result, now, name, incident),
        )
        self.successes.pop(name, None)
        self.journal.record(name, "restart", incident, result)
        event("service_outcome", service=name, result=result, started=incident)

    def sample(self, name):
        with self.slots[name]:
            health, boot, _ = self.transport(Path("/channels") / name / "guard.sock")
            now = self.clock()
            with self.lock, self.db:
                last = self.samples.get(name)
                since = now
                if last and last[:2] == (health, boot) and now - last[3] <= 10:
                    since = last[2]
                self.samples[name] = (health, boot, since, now)
                if health != 0 or not last or last[2] != since:
                    self.journal.invalidate("cancelled", name)
                self.journal.expire()
                run = self._pending(name)
                if not run:
                    return
                if now >= run["attempted"] + VERIFY_TIMEOUT:
                    self._finish(name, run["incident"], "timeout", now)
                elif health == 1 and boot != run["prior_boot"]:
                    first = self.successes.get(name)
                    if first and first[0] == boot and INTERVAL <= now - first[1] <= 10:
                        self._finish(name, run["incident"], "verified", now)
                    else:
                        self.successes[name] = (boot, now)
                else:
                    self.successes.pop(name, None)

    def _limits(self, name, now):
        return self.db.execute(
            "SELECT count(*), max(attempted) FROM recoveries WHERE service=? AND attempted>?",
            (name, now - WINDOW),
        ).fetchone()

    def _plan(self, name, now):
        if self._pending(name):
            return "verifying"
        if self.journal.until(name):
            return "maintenance"
        if not self.active or self.registry[name] == "observe":
            return "observe"
        attempts, last = self._limits(name, now)
        if attempts >= BUDGET:
            return "circuit_open"
        if last is not None and now - last < COOLDOWN:
            return "cooldown"
        health, _, since, sampled = self.samples.get(name, (-1, "", 0, 0))
        if now - sampled > 10 or health < 0:
            return "unknown"
        if health == 1:
            return "healthy"
        return "eligible" if now - since >= HOLD else "holding"

    def _reserve(self, name, incident, ticket=None):
        now = self.clock()
        if not -5 <= now - incident <= 3600:
            return "stale", None
        if self.db.execute("SELECT 1 FROM recoveries WHERE service=? AND incident=?",
                           (name, incident)).fetchone():
            return "duplicate", None
        plan = self._plan(name, now)
        if plan != "eligible":
            return plan, None
        _, boot, since, _ = self.samples[name]
        if incident < since - 5:
            return "stale", None
        case = self.journal.lookup(name, "restart", incident)
        if case and case["state"] in ("denied", "expired", "cancelled", "interrupted", "resolved"):
            return "duplicate", None
        if self.registry[name] == "manual":
            if ticket is None:
                self.journal.record(name, "restart", incident, "waiting", boot)
                return "waiting", None
            if (not case or case["id"] != ticket or case["state"] != "waiting"
                    or case["boot"] != boot or now >= case["expires"]):
                raise Conflict("Approval no longer available")
            self.journal.update(ticket, "approved")
        elif ticket is not None:
            raise Conflict("Service policy changed")
        self.journal.record(name, "restart", incident, "dispatching")
        self.db.execute("DELETE FROM recoveries WHERE attempted < ?", (now - RETENTION,))
        self.db.execute("INSERT INTO recoveries VALUES (?,?,?,?,'verifying',NULL)",
                        (name, incident, now, boot))
        return "reserved", boot

    def _act(self, name, incident, ticket=None):
        with self.slots[name]:
            with self.lock, self.db:
                decision, boot = self._reserve(name, incident, ticket)
                if ticket is not None and not boot:
                    raise Conflict("Approval is no longer eligible")
                if not boot and decision not in ("waiting", "verifying", "duplicate", "stale"):
                    self.journal.record(name, "restart", incident, decision)
            if not boot:
                return decision
            # Reservation is durable before the request. An uncertain response never retries.
            event("service_dispatch", service=name, started=incident)
            reply = self.transport(Path("/channels") / name / "guard.sock", boot)
            health, current, accepted = reply
            if current == boot and accepted:
                with self.lock, self.db:
                    self.journal.record(name, "restart", incident, "requested")
                return "requested"
            if current == boot and health == 1:
                with self.lock, self.db:
                    self._finish(name, incident, "cleared", self.clock())
                return "cleared"
            with self.lock, self.db:
                self.journal.record(name, "restart", incident, "uncertain")
            return "uncertain"

    def review(self, ticket, approve):
        if type(ticket) is not int or ticket <= 0 or ticket >= 2**63:
            raise ValueError("Invalid incident")
        with self.lock, self.db:
            case = self.journal.ticket(ticket)
            if not case or case["state"] != "waiting" or case["expires"] <= self.clock():
                raise Conflict("Request unavailable")
            name = case["service"]
            if self.registry.get(name) != "manual" or not self.active:
                raise Conflict("Policy changed")
            if not approve:
                self.journal.update(ticket, "denied")
                return "denied"
        return self._act(name, case["started"], ticket)

    def maintenance(self, name, minutes):
        if name not in self.registry:
            raise ValueError("Unknown service")
        with self.slots[name], self.lock, self.db:
            self.journal.maintenance(name, minutes)

    def process(self, name, status, incident):
        if name not in self.registry:
            return "ignored"
        result = "resolved" if status == "resolved" else self._act(name, incident)
        with self.lock:
            if status == "resolved":
                with self.db:
                    self.journal.record(name, "restart", incident, "resolved")
            key = (name, result)
            self.decisions[key] = self.decisions.get(key, 0) + 1
        event("service_decision", service=name, result=result, started=incident)
        return result

    def report(self):
        with self.lock:
            now = self.clock()
            services = []
            for name, mode in self.registry.items():
                health, _, since, sampled = self.samples.get(name, (-1, "", 0, 0))
                if now - sampled > 10:
                    health = -1
                attempts, _ = self._limits(name, now)
                latest = self.db.execute(
                    "SELECT result,finished,attempted FROM recoveries WHERE service=? "
                    "ORDER BY attempted DESC LIMIT 1", (name,)
                ).fetchone()
                services.append({
                    "name": name, "mode": mode if self.active else "observe",
                    "health": health, "plan": self._plan(name, now), "attempts": attempts,
                    "until": self.journal.until(name),
                    "last": latest["result"] if latest else "none",
                    "recovery_seconds": round(latest["finished"] - latest["attempted"], 2)
                    if latest and latest["result"] == "verified" else None,
                })
            history = [
                dict(row) for row in self.db.execute(
                    "SELECT service,incident,attempted,result,finished FROM recoveries "
                    "WHERE attempted >= ? ORDER BY attempted DESC LIMIT 50", (now - RETENTION,)
                ) if row["service"] in self.registry
            ]
            return {"services": services, "history": history}

    def metrics(self):
        lines = []
        for row in self.report()["services"]:
            tag = '{service="' + row["name"] + '"}'
            for metric, value in {
                "health": row["health"], "active": int(row["mode"] == "active"),
                "manual": int(row["mode"] == "manual"),
                "maintenance": int(bool(row["until"])),
                "attempts_15m": row["attempts"], "circuit_open": int(row["attempts"] >= BUDGET),
                "verifying": int(row["last"] == "verifying"),
                "timeout": int(row["last"] == "timeout"),
            }.items():
                lines.append(f"selfheal_service_{metric}{tag} {value}")
            if row["recovery_seconds"] is not None:
                lines.append(f'selfheal_service_recovery_seconds{tag} {row["recovery_seconds"]}')
        with self.lock:
            for (name, result), count in sorted(self.decisions.items()):
                lines.append(f'selfheal_service_decisions_total{{service="{name}",result="{result}"}} {count}')
        return "".join(line + "\n" for line in lines)


def display(report, history):
    rows = report["history" if history else "services"]
    if history:
        print("ATTEMPTED (UTC)       SERVICE               OUTCOME      ELAPSED")
        for row in rows:
            when = datetime.fromtimestamp(row["attempted"], timezone.utc)
            elapsed = f'{row["finished"] - row["attempted"]:.1f}s' if row["finished"] else "-"
            print(f'{when:%Y-%m-%d %H:%M:%S}   {row["service"]:20}  {row["result"]:11}  {elapsed}')
    else:
        print("SERVICE               MODE     HEALTH    PLAN           USED/15m  LAST")
        for row in rows:
            health = {-1: "unknown", 0: "failed", 1: "healthy"}[row["health"]]
            print(f'{row["name"]:20}  {row["mode"]:7}  {health:8}  {row["plan"]:13}  '
                  f'{row["attempts"]}/{BUDGET}       {row["last"]}')
    if not rows:
        print("No recovery attempts recorded." if history else "No services configured.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("view", nargs="?", choices=["plan", "history"], default="plan")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    with urlopen("http://127.0.0.1:8081/fleet", timeout=4) as response:
        data = json.load(response)
    if args.json:
        print(json.dumps(data[args.view if args.view == "history" else "services"], indent=2))
    else:
        display(data, args.view == "history")
