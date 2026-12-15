import http.client
import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from threading import Thread

from selfheal.actions import DAY, Workload
from selfheal.common import Server, secret
from selfheal.demo import DemoHandler
from selfheal.inject import inject
from selfheal.listener import Listener, MAX_BODY, dispatch
from selfheal.policy import Policy


class IncidentTests(unittest.TestCase):
    def start(self, handler, app):
        server = Server(("127.0.0.1", 0), handler, app)
        thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server, thread

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.app = Workload(self.root, "demo-token")
        self.demo, self.worker = self.start(DemoHandler, self.app)
        send = partial(dispatch, token=self.app.token, address=self.demo.server_address)
        self.policy = Policy(":memory:", send, "active")
        self.addCleanup(self.policy.db.close)
        self.listener, _ = self.start(Listener, self.policy)
        self.listener.token = "inbox-token"

    def request(self, body=None, token="inbox-token", path="/alerts", demo=False,
                mime="application/json"):
        target = self.demo if demo else self.listener
        conn = http.client.HTTPConnection(*target.server_address, timeout=3)
        try:
            headers = {"Authorization": "Bearer " + token, "Content-Type": mime}
            conn.request("GET" if body is None else "POST", path, body, headers)
            response = conn.getresponse()
            return response.status, response.read().decode()
        finally:
            conn.close()

    def batch(self, *names):
        return json.dumps({"version": "4", "alerts": [
            {"labels": {"alertname": name, "scope": "lab", "job": "demo",
                        "instance": "demo:8080"}, "status": "firing",
             "startsAt": datetime.now(timezone.utc).isoformat()}
            for name in names
        ]})

    def test_reject_bad_http_requests(self):
        self.assertEqual(401, self.request("{}", token="wrong")[0])
        self.assertEqual(401, self.request("", path="/repair/restart", demo=True)[0])
        self.assertEqual(400, self.request("{")[0])
        self.assertEqual(415, self.request("{}", mime="text/plain")[0])
        self.assertEqual(404, self.request("", path="/other")[0])
        self.assertEqual(413, self.request("x" * (MAX_BODY + 1))[0])

    def test_complete_drill_over_http(self):
        original = secret(self.app.key)
        self.assertEqual(200, self.request(token=original, demo=True, path="/private")[0])
        inject(self.root, "all")
        self.assertEqual(503, self.request(path="/healthz", demo=True)[0])
        body = self.batch("DemoUnhealthy", "DemoKeyExpiring", "DemoArchivePressure")
        self.assertEqual(200, self.request(body)[0])
        self.worker.join(2)
        self.assertFalse(self.worker.is_alive())
        self.assertEqual([], list(self.app.eligible()))
        self.assertNotEqual(original, secret(self.app.key))
        # Simulate the Docker restart policy in the local test.
        new = Workload(self.root, self.app.token)
        self.demo, _ = self.start(DemoHandler, new)
        self.assertEqual(200, self.request(path="/healthz", demo=True)[0])
        self.assertEqual(401, self.request(token=original, path="/private", demo=True)[0])
        self.assertEqual(200, self.request(token=secret(new.key), path="/private", demo=True)[0])
        self.assertEqual(200, self.request(body)[0])
        _, metrics = self.request(path="/metrics")
        self.assertEqual(3, metrics.count('result="duplicate"'))
        self.assertNotIn(original, metrics)

    def test_fresh_state_prevents_action(self):
        key = secret(self.app.key)
        self.request(self.batch("DemoUnhealthy", "DemoKeyExpiring", "DemoArchivePressure"))
        self.assertEqual(key, secret(self.app.key))
        self.assertTrue(self.worker.is_alive())
        self.assertEqual(3, self.policy.metrics().count('result="cleared"'))

    def test_prune_scope_age_and_file_type(self):
        folder = self.app.archives
        live, recent = folder / "access.log", folder / "access-20000102-23.log"
        live.write_text("preserve")
        recent.write_text("recent")
        link = folder / "access-20000102-00.log"
        link.symlink_to(live)
        old = time.time() - 2 * DAY
        os.utime(live, (old, old))
        os.utime(link, (old, old), follow_symlinks=False)
        inject(self.root, "prune")
        self.assertEqual(200, self.app.repair("prune"))
        self.assertEqual({live, recent, link}, set(folder.iterdir()))
        self.assertEqual(204, self.app.repair("prune"))

    def test_prune_caps_file_count(self):
        for i in range(40):
            path = self.app.archives / f"access-20000101-{i:02}.log"
            path.write_bytes(b"x" * 30000)
            os.utime(path, (10, 10))
        self.assertEqual(200, self.app.repair("prune"))
        self.assertEqual(8, len(list(self.app.eligible())))

    def test_secret_validation(self):
        self.app.key.write_text("weak")
        with self.assertRaises(ValueError):
            secret(self.app.key)
