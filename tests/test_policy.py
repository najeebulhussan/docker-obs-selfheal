import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from selfheal.policy import Policy, parse

NOW = 1800000000


def alert(name="DemoUnhealthy", status="firing", when=NOW, **extras):
    return {
        "status": status,
        "startsAt": datetime.fromtimestamp(when, timezone.utc).isoformat(),
        "labels": {
            "alertname": name, "job": "demo", "instance": "demo:8080",
            "scope": "lab", **extras,
        },
    }


def payload(*alerts):
    return {"version": "4", "alerts": list(alerts)}


class PolicyTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / "test.sqlite"
        self.calls = []
        self.now = NOW
        self.policy = self.create()

    def create(self, mode="active"):
        p = Policy(self.path, lambda a: self.calls.append(a) or "applied", mode, lambda: self.now)
        self.addCleanup(p.db.close)
        return p

    def send(self, *alerts):
        return self.policy.process(parse(payload(*alerts)))

    def test_reject_invalid_batch_before_side_effects(self):
        for data in [
            None, {}, payload(), payload(alert(), None), payload(alert(), alert(status="bad")),
            payload(alert(name=["one"])), payload(*[alert()] * 33),
            payload(dict(alert(), startsAt="2026-01-01")),
            dict(payload(alert()), version="3"),
        ]:
            with self.subTest(data=str(data)[:60]), self.assertRaises(ValueError):
                self.policy.process(parse(data))
        self.assertEqual([], self.calls)

    def test_scope_and_lifetime(self):
        self.send(
            alert("Other"), alert(status="resolved"), alert(when=NOW - 3601),
            alert(when=NOW + 31), alert(job="other"), alert(instance="db:5432"),
            alert(scope="prod"),
        )
        self.assertEqual([], self.calls)
        self.assertIn('result="stale"} 2', self.policy.metrics())
        self.assertIn('result="ignored"} 4', self.policy.metrics())

    def test_never_dispatch_from_extra_labels(self):
        self.send(alert(action="delete", url="https://example.invalid", target="db"))
        self.assertEqual(["restart"], self.calls)
        self.assertNotIn("delete", self.policy.metrics())

    def test_order_and_mixed_status(self):
        self.send(alert(), alert("DemoKeyExpiring", status="resolved"), alert("DemoArchivePressure"))
        self.assertEqual(["prune", "restart"], self.calls)

    def test_mode(self):
        self.policy = self.create("observe")
        self.send(alert())
        self.assertIn('result="observed"', self.policy.metrics())
        self.assertEqual([], self.calls)
        with self.assertRaises(ValueError):
            self.create("typo")

    def test_persistent_dedup_and_independent_cooldown(self):
        self.send(alert())
        self.policy = self.create()
        self.now += 5
        self.send(alert(), alert(when=self.now), alert("DemoKeyExpiring"))
        self.assertIn('result="cooldown"', self.policy.metrics())
        self.assertIn('result="duplicate"', self.policy.metrics())
        self.now += 60
        self.send(alert(), alert(when=self.now))
        self.assertEqual(["restart", "rotate", "restart"], self.calls)

    def test_concurrent_deliveries(self):
        with ThreadPoolExecutor(8) as pool:
            self.assertEqual([200] * 30, list(pool.map(self.send, [alert()] * 30)))
        self.assertEqual(["restart"], self.calls)

    def test_retry_after_error(self):
        self.policy.dispatch = lambda _: "error"
        self.assertEqual(503, self.send(alert()))
        self.assertEqual(503, self.send(alert()))
        self.now += 5
        self.policy = self.create()
        self.assertEqual(200, self.send(alert()))
        self.assertEqual(["restart"], self.calls)
