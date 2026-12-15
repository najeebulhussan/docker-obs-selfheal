import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import tomllib
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from selfheal.fleet import Fleet, UNKNOWN, exchange
from selfheal.onboard import compile_overlay
from selfheal.policy import Policy, parse


class InventoryTests(unittest.TestCase):
    def test_separate_permissions_and_commands(self):
        doc = tomllib.loads(Path("examples/services.toml").read_text())
        overlay = compile_overlay(doc)
        services = overlay["services"]
        self.assertIn("--active", services["catalog"]["entrypoint"])
        self.assertNotIn("--active", services["reports"]["entrypoint"])
        self.assertNotIn("guard-catalog", str(services["reports"]))
        self.assertNotIn("docker.sock", str(overlay))
        self.assertTrue(all(v.endswith(":ro") for v in services["listener"]["volumes"]))
        self.assertEqual(services["catalog"]["command"], doc["services"]["catalog"]["command"])

    def test_invalid_inventory(self):
        good = dict(command=["app"], port=8000)
        for name, changes in [
            ("demo", {}), ("../../file", {}), ("api", {"mode": "auto"}),
            ("api", {"url": "http://example.test"}), ("api", {"port": True}),
            ("api", {"command": "shell text"}), ("api", {"path": "http://example.test"}),
        ]:
            with self.subTest(name=name, fields=changes), self.assertRaises(ValueError):
                compile_overlay({"services": {name: good | changes}})

    def test_limit_and_dollar_escape(self):
        row = {"command": ["app", "$USER"], "port": 9000}
        with self.assertRaises(ValueError):
            compile_overlay({"services": {f"api{i}": row for i in range(13)}})
        cfg = compile_overlay({"services": {"api": row}})
        self.assertEqual(cfg["services"]["api"]["command"], ["app", "$$USER"])


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.now = 1800000000
        self.start = self.now
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "test.sqlite"
        self.sent = []
        self.values = {"api": (0, "a"), "reports": (0, "r")}
        self.fleet = self.create()

    def create(self, mode="active"):
        fleet = Fleet(self.db, {"api": "active", "reports": "observe"}, mode,
                      clock=lambda: self.now, transport=self.transport)
        self.addCleanup(fleet.db.close)
        return fleet

    def transport(self, path, expected=None):
        health, boot = self.values[path.parent.name]
        if expected:
            self.sent.append((path.parent.name, expected))
        return health, boot, expected == boot and health == 0

    def hold(self):
        for _ in range(8):
            self.fleet.sample("api")
            self.fleet.sample("reports")
            self.now += 3

    def send(self, name="api", started=None):
        return self.fleet.process(name, "firing", started or self.start)

    def test_labels_cannot_add_a_target(self):
        labels = {"service": "api", "alertname": "ServiceUnhealthy", "scope": "fleet",
                  "job": "listener", "instance": "listener:8081"}
        alert = {"labels": labels, "status": "firing",
                 "startsAt": datetime.fromtimestamp(self.now, timezone.utc).isoformat()}
        body = {"version": "4", "alerts": [alert]}
        self.assertEqual(parse(body)[0][0], None)
        self.assertEqual(parse(body, self.fleet.registry)[0][0], "service/api")
        for field in labels:
            alert["labels"] = {**labels, field: "other"}
            self.assertIsNone(parse(body, self.fleet.registry)[0][0])
        self.assertEqual(self.send("unknown"), "ignored")

    def test_policy_routes_to_guard_only(self):
        self.hold()
        policy = Policy(":memory:", self.fail, "active", fleet=self.fleet)
        self.addCleanup(policy.db.close)
        self.assertEqual(policy.process([("service/api", "firing", self.start)]), 200)
        self.assertEqual(self.sent, [("api", "a")])
        self.assertIn('selfheal_service_verifying{service="api"} 1', policy.metrics())

    def test_no_action_for_observed_resolved_stale_or_unknown(self):
        self.assertEqual(self.send(), "unknown")
        self.fleet.sample("api")
        self.assertEqual(self.send(), "holding")
        self.hold()
        self.assertEqual(self.send("reports"), "observe")
        self.assertEqual(self.send(started=self.start - 60), "stale")
        self.assertEqual(self.send(started=self.start - 4000), "stale")
        self.assertEqual(self.fleet.process("api", "resolved", self.start), "resolved")
        self.fleet = self.create("observe")
        self.hold()
        self.assertEqual(self.send(), "observe")
        self.assertFalse(self.sent)

    def test_only_one_dispatch_for_concurrent_duplicates(self):
        self.hold()
        with ThreadPoolExecutor(8) as pool:
            results = list(pool.map(lambda _: self.send(), range(20)))
        self.assertEqual(results.count("requested"), 1)
        self.assertEqual(results.count("duplicate"), 19)
        self.assertEqual(len(self.sent), 1)

    def test_verify_only_after_new_boot_and_two_checks(self):
        self.hold()
        self.assertEqual(self.send(), "requested")
        self.fleet = self.create()
        self.assertEqual(self.send(), "duplicate")
        for boot in ["a", "a", "b", "c"]:
            self.now += 3
            self.values["api"] = (1, boot)
            self.fleet.sample("api")
            self.assertEqual(self.fleet.report()["history"][0]["result"], "verifying")
        self.now += 3
        self.fleet.sample("api")
        self.assertEqual(self.fleet.report()["history"][0]["result"], "verified")
        self.assertEqual(self.send(started=self.now), "cooldown")
        self.assertIn("selfheal_service_recovery_seconds", self.fleet.metrics())

    def test_timeout_budget_and_window(self):
        for i in range(2):
            self.values["api"] = (0, str(i))
            started = self.now
            self.hold()
            self.assertEqual(self.send(started=started), "requested")
            self.now += 76
            self.fleet.sample("api")
            self.assertEqual(self.fleet.report()["history"][0]["result"], "timeout")
            self.now += 20
        self.fleet = self.create()
        self.hold()
        self.assertEqual(self.send(started=self.now), "circuit_open")
        self.now += 901
        self.hold()
        self.assertEqual(self.send(started=self.now), "requested")

    def test_uncertain_dispatch_is_never_replayed(self):
        self.hold()
        self.fleet.transport = lambda *args: UNKNOWN
        self.assertEqual(self.send(), "uncertain")
        self.assertEqual(self.send(), "duplicate")
        self.assertEqual(self.send(started=self.now), "verifying")

    def test_precondition_cleared_at_guard(self):
        self.hold()
        self.values["api"] = (1, "a")
        self.assertEqual(self.send(), "cleared")
        self.assertEqual(self.fleet.report()["history"][0]["result"], "cleared")


@unittest.skipUnless(sys.platform.startswith("linux"), "Unix socket and process group test")
class GuardIntegrationTests(unittest.TestCase):
    def setUp(self):
        try:
            with socket.socket(socket.AF_UNIX):
                pass
        except PermissionError:
            if os.getenv("GITHUB_ACTIONS"):
                raise
            self.skipTest("Local sandbox denies AF_UNIX. Required on GitHub Actions.")

    def launch(self, active):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        # Run a real child listening on a kernel-assigned loopback port.
        script = """
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
class App(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(int(Path("code").read_text()))
        self.end_headers()
    def log_message(self, *args):
        pass
server = HTTPServer(("127.0.0.1", 0), App)
Path("port").write_text(str(server.server_port))
server.serve_forever()
"""
        controller = """
import sys
from pathlib import Path
from selfheal import guard
root = Path(sys.argv[1])
original = guard.probe
guard.probe = lambda p, path: original(int((root / "port").read_text()), path) if (root / "port").exists() else -1
guard.serve(root, 8000, "/healthz", sys.argv[2]=="active", [sys.executable, "-c", sys.argv[3]])
"""
        (folder / "code").write_text("200")
        proc = subprocess.Popen(
            [sys.executable, "-c", controller, tmp.name, "active" if active else "observe", script],
            cwd=tmp.name, env=dict(os.environ, PYTHONPATH=str(Path.cwd())),
        )
        def cleanup():
            if proc.poll() is None:
                proc.send_signal(signal.SIGTERM)
            proc.wait(timeout=10)
        self.addCleanup(cleanup)
        sock = folder / "guard.sock"
        for _ in range(100):
            health, boot, _ = exchange(sock)
            if health == 1:
                return folder, sock, proc, boot
            time.sleep(0.03)
        self.fail("guard failed to become healthy")

    def test_guard_checks_boot_and_current_health(self):
        folder, sock, proc, boot = self.launch(True)
        self.assertEqual(exchange(sock, boot), (1, boot, False))
        (folder / "code").write_text("404")
        self.assertEqual(exchange(sock, boot), (-1, boot, False))
        (folder / "code").write_text("503")
        self.assertEqual(exchange(sock, "stale"), UNKNOWN)
        self.assertEqual(exchange(sock, boot), (0, boot, True))
        self.assertEqual(proc.wait(timeout=5), 0)

    def test_observer_refuses_restart_on_socket(self):
        folder, sock, proc, boot = self.launch(False)
        (folder / "code").write_text("500")
        self.assertEqual(exchange(sock, boot), UNKNOWN)
        self.assertEqual(exchange(sock), (0, boot, False))
        self.assertIsNone(proc.poll())
