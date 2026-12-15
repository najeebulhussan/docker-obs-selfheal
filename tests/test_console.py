import http.client
import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from selfheal.common import Server
from selfheal.console import Console, ConsoleHandler
from selfheal.fleet import Fleet
from selfheal.journal import Conflict
from selfheal.policy import Policy


class OperatorTests(unittest.TestCase):
    def setUp(self):
        self.now = self.start = 1800000000
        self.boot = "a" * 32
        self.health = 0
        self.sent = []
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "fleet.db"
        self.prepare()

    def prepare(self):
        def transport(path, expected=None):
            if expected:
                self.sent.append(expected)
            return self.health, self.boot, bool(expected and self.health == 0 and expected == self.boot)

        self.fleet = Fleet(self.path, {"orders": "manual"}, "active", lambda: self.now, transport)
        self.policy = Policy(":memory:", lambda action: self.fail(action), "active",
                             lambda: self.now, fleet=self.fleet)
        self.app = Console(self.policy, "x" * 64, lambda: {"demo": 1, "health": 1})
        self.addCleanup(self.fleet.db.close)
        self.addCleanup(self.policy.db.close)

    def ticket(self):
        for _ in range(8):
            self.fleet.sample("orders")
            self.now += 3
        self.assertEqual(self.fleet.process("orders", "firing", self.start), "waiting")
        self.assertEqual(self.sent, [])
        return self.app.state()["incidents"][0]["id"]

    def test_one_approval_even_under_contention(self):
        number = self.ticket()
        def approve(_):
            try:
                return self.fleet.review(number, True)
            except Conflict:
                return "conflict"
        with ThreadPoolExecutor(5) as pool:
            self.assertEqual(list(pool.map(approve, range(12))).count("requested"), 1)
        self.assertEqual(len(self.sent), 1)
        self.health, self.boot = 1, "b" * 32
        for _ in range(2):
            self.now += 3
            self.fleet.sample("orders")
        self.assertEqual([x["step"] for x in self.app.state()["incidents"][0]["events"]],
                         ["waiting", "approved", "dispatching", "requested", "verified"])

    def test_deny_survives_notifications(self):
        number = self.ticket()
        self.fleet.review(number, False)
        self.fleet.process("orders", "firing", self.start)
        self.assertEqual(self.app.state()["incidents"][0]["state"], "denied")
        self.assertFalse(self.sent)

    def test_clear_cancels(self):
        number = self.ticket()
        self.health = 1
        self.fleet.sample("orders")
        with self.assertRaises(Conflict):
            self.fleet.review(number, True)
        self.assertFalse(self.sent)

    def test_expired_request_is_inert(self):
        number = self.ticket()
        self.now += 601
        with self.assertRaises(Conflict):
            self.fleet.review(number, True)
        self.assertEqual(self.app.state()["incidents"][0]["state"], "expired")

    def test_control_restart_invalidates_approval(self):
        number = self.ticket()
        self.prepare()
        self.assertEqual(self.app.state()["incidents"][0]["state"], "interrupted")
        with self.assertRaises(Conflict):
            self.fleet.review(number, True)

    def test_window_survives_restart(self):
        number = self.ticket()
        self.app.change(dict(action="maintenance", service="orders", minutes=15))
        self.prepare()
        self.assertEqual(self.fleet.report()["services"][0]["plan"], "maintenance")
        with self.assertRaises(Conflict):
            self.fleet.review(number, True)
        self.now += 901
        self.assertIsNone(self.fleet.report()["services"][0]["until"])

    def test_demo_maintenance_blocks_dispatch(self):
        self.app.change(dict(action="maintenance", service="demo", minutes=15))
        self.policy.process([("rotate", "firing", self.now)])
        self.assertEqual(self.app.state()["incidents"][0]["state"], "maintenance")
        for mins in (True, 3, -1, 180):
            with self.assertRaises(ValueError):
                self.app.change(dict(action="maintenance", service="orders", minutes=mins))

    def test_http_boundaries(self):
        server = Server(("127.0.0.1", 0), ConsoleHandler, self.app)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        origin = "http://127.0.0.1:" + str(server.server_port)
        def req(path, body=None, auth=True, ref=origin, host=None):
            conn = http.client.HTTPConnection(*server.server_address, timeout=2)
            headers = {"Content-Type": "application/json", "Origin": ref}
            if auth:
                headers["Authorization"] = "Bearer " + self.app.key
            if host:
                headers["Host"] = host
            conn.request("POST" if body else "GET", path, body, headers)
            response = conn.getresponse()
            data = response.read()
            conn.close()
            self.assertNotIn(self.app.key.encode(), data)
            return response.status
        self.assertEqual(req("/"), 200)
        self.assertEqual(req("/api/state", auth=False), 401)
        self.assertEqual(req("/api/state", host="attacker.invalid"), 403)
        self.assertEqual(req("/api/state"), 200)
        self.assertEqual(req("/api/decision", "{}", ref="https://other.invalid"), 403)
        self.assertEqual(req("/api/decision", "X" * 1200), 400)
        self.assertEqual(req("/api/decision", '{"action":"restart","service":"orders"}'), 400)
        payload = json.dumps({"action": "approve", "id": self.ticket()})
        self.assertEqual(req("/api/decision", payload, auth=False), 401)
        self.assertEqual(req("/api/decision", payload), 200)
        self.assertEqual(req("/api/decision", payload), 409)
