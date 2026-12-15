"""Alertmanager v4 decoding and durable per-action limits for one listener."""

import sqlite3
import time
from collections import Counter
from datetime import datetime
from threading import Lock

from .common import event

ACTIONS = {
    "DemoArchivePressure": "prune",
    "DemoKeyExpiring": "rotate",
    "DemoUnhealthy": "restart",
}
MAX_AGE = 3600
COOLDOWN = 60
MAX_ALERTS = 32


def parse(payload, services=()):
    if not isinstance(payload, dict) or payload.get("version") != "4":
        raise ValueError("Unsupported webhook")
    alerts = payload.get("alerts")
    if not isinstance(alerts, list) or not 1 <= len(alerts) <= MAX_ALERTS:
        raise ValueError("Invalid batch")
    batch = []
    for alert in alerts:
        if not isinstance(alert, dict) or not isinstance(alert.get("labels"), dict):
            raise ValueError("Invalid alert")
        labels = alert["labels"]
        if not all(isinstance(value, str) for value in labels.values()):
            raise ValueError("Invalid label")
        status = alert.get("status")
        if status not in ("firing", "resolved"):
            raise ValueError("Invalid status")
        started = alert.get("startsAt")
        if not isinstance(started, str):
            raise ValueError("Missing start")
        dt = datetime.fromisoformat(started)
        if dt.tzinfo is None:
            raise ValueError("Missing time zone")
        action = ACTIONS.get(labels.get("alertname"))
        if any(labels.get(k) != v for k, v in {
            "job": "demo", "instance": "demo:8080", "scope": "lab"
        }.items()):
            action = None
        name = labels.get("service")
        if name in services and all(labels.get(k) == v for k, v in {
            "alertname": "ServiceUnhealthy", "job": "listener",
            "instance": "listener:8081", "scope": "fleet",
        }.items()):
            action = "service/" + name
        batch.append((action, status, dt.timestamp()))
    # Handle other repairs first if all three alerts arrive together.
    return sorted(batch, key=lambda item: item[0] == "restart")


class Policy:
    def __init__(self, path, dispatch, mode, clock=time.time, fleet=None):
        if mode not in ("active", "observe"):
            raise ValueError("HEAL_MODE must be active or observe")
        self.mode = mode
        self.fleet = fleet
        self.dispatch = dispatch
        self.clock = clock
        self.lock = Lock()
        # Pre-initialize the error series so the first failure registers as an increase.
        self.counts = Counter({(a, "error"): 0 for a in ACTIONS.values()})
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS attempts (action TEXT, started REAL, "
            "at REAL, outcome TEXT, PRIMARY KEY(action, started))"
        )

    def decide(self, action, status, started):
        if not action:
            return "ignored"
        if status == "resolved":
            return "resolved"
        now = self.clock()
        if not -30 <= now - started <= MAX_AGE:
            return "stale"
        if self.fleet:
            with self.fleet.lock:
                if self.fleet.journal.until("demo"):
                    return "maintenance"
        if self.mode == "observe":
            return "observed"
        with self.db:
            self.db.execute("DELETE FROM attempts WHERE at < ?", (now - MAX_AGE - 60,))
            previous = self.db.execute(
                "SELECT outcome, at FROM attempts WHERE action=? AND started=?",
                (action, started),
            ).fetchone()
            if previous and previous[0] != "error":
                return "duplicate"
            last = self.db.execute(
                "SELECT max(at) FROM attempts WHERE action=? AND outcome != 'error'",
                (action,),
            ).fetchone()[0]
            if last is not None and now - last < COOLDOWN:
                return "cooldown"
            if previous and now - previous[1] < 5:
                return "retry"
            # Commit before I/O. After a crash, treat uncertainty as a prior attempt.
            self.db.execute(
                "INSERT OR REPLACE INTO attempts VALUES (?, ?, ?, 'pending')",
                (action, started, now),
            )
        event("dispatch", action=action, started=started)
        result = self.dispatch(action)
        with self.db:
            self.db.execute(
                "UPDATE attempts SET outcome=? WHERE action=? AND started=?",
                (result, action, started),
            )
        return result

    def process(self, batch):
        retry = False
        for action, status, started in batch:
            if action and action.startswith("service/"):
                if self.fleet:
                    self.fleet.process(action.split("/", 1)[1], status, started)
                continue
            with self.lock:
                outcome = self.decide(action, status, started)
                if self.fleet and action and outcome != "stale":
                    with self.fleet.lock, self.fleet.db:
                        self.fleet.journal.record("demo", action, started, outcome)
                self.counts[action or "unknown", outcome] += 1
                event("decision", action=action or "unknown", result=outcome, started=started)
                retry |= outcome in ("error", "retry")
        return 503 if retry else 200

    def metrics(self):
        with self.lock:
            rows = [
                "# TYPE selfheal_active gauge",
                f"selfheal_active {int(self.mode == 'active')}",
                "# TYPE selfheal_decisions_total counter",
            ]
            rows.extend(
                f'selfheal_decisions_total{{action="{a}",result="{r}"}} {n}'
                for (a, r), n in sorted(self.counts.items())
            )
        return "\n".join(rows) + "\n" + (self.fleet.metrics() if self.fleet else "")
