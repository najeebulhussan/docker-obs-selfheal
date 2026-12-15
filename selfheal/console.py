"""Separate operator HTTP surface. The Alertmanager listener never serves the UI."""

import json
import re
import sqlite3
import threading
import time
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

from .common import Handler, Server, event
from .journal import Conflict

WEB = Path(__file__).parent / "web"
ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/app.css": ("app.css", "text/css")}
JOBS = ("demo", "listener", "prometheus", "alertmanager", "loki")


def telemetry():
    params = urlencode({"query": '{__name__=~"up|demo_healthy"}'})
    with urlopen("http://prometheus:9090/api/v1/query?" + params, timeout=2) as response:
        rows = json.load(response)["data"]["result"]
    result = {job: -1 for job in JOBS}
    for row in rows:
        metric = row["metric"]
        if metric["__name__"] == "up" and metric["job"] in JOBS:
            result[metric["job"]] = int(float(row["value"][1]))
        if metric["__name__"] == "demo_healthy" and metric["job"] == "demo":
            result["health"] = int(float(row["value"][1]))
    return result


class Console:
    def __init__(self, policy, key, read=telemetry):
        self.policy, self.key, self.read = policy, key, read
        self.fleet = policy.fleet
        self.cached, self.fetched = {}, -1e9
        self.lock = threading.Lock()

    def state(self):
        with self.lock:
            if time.monotonic() - self.fetched >= 4:
                try:
                    self.cached = self.read()
                except (OSError, KeyError, ValueError, TypeError):
                    self.cached = {}
                self.fetched = time.monotonic()
            sources = self.cached.copy()
        fleet = self.fleet
        with fleet.lock, fleet.db:
            now = fleet.clock()
            fleet.journal.cleanup()
            services = fleet.report()["services"]
            until = fleet.journal.until("demo")
            health = sources.get("health", -1) if sources.get("demo") == 1 else -1
            services.insert(0, dict(name="demo", mode=self.policy.mode, health=health,
                                    plan="maintenance" if until else "lab", attempts=None, until=until))
            return {"now": now, "services": services, "sources": sources,
                    "incidents": fleet.journal.snapshot()}

    def change(self, body):
        if not isinstance(body, dict):
            raise ValueError
        action = body.get("action")
        if action in ("approve", "deny") and set(body) == {"action", "id"}:
            return self.fleet.review(body["id"], action == "approve")
        if action == "maintenance" and set(body) == {"action", "service", "minutes"}:
            name = body["service"]
            if not isinstance(name, str):
                raise ValueError
            if name == "demo":
                with self.policy.lock, self.fleet.lock, self.fleet.db:
                    self.fleet.journal.maintenance(name, body["minutes"])
            else:
                self.fleet.maintenance(name, body["minutes"])
            return "updated"
        raise ValueError


class ConsoleHandler(Handler):
    def send_data(self, code, data, mime="application/json"):
        raw = data if isinstance(data, bytes) else json.dumps(data, allow_nan=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; "
                         "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(raw)

    def allowed(self):
        hosts = self.headers.get_all("Host", [])
        if len(hosts) != 1 or not re.fullmatch(r"(127\.0\.0\.1|localhost)(:\d{1,5})?", hosts[0]):
            return False
        origins = self.headers.get_all("Origin", [])
        return origins == ["http://" + hosts[0]] or (not origins and self.command == "GET")

    def do_GET(self):
        if not self.allowed():
            return self.send_data(403, {})
        if self.path in ASSETS:
            name, mime = ASSETS[self.path]
            return self.send_data(200, (WEB / name).read_bytes(), mime)
        if self.path != "/api/state":
            return self.send_data(404, {})
        if not self.authorized(self.server.app.key):
            return self.send_data(401, {})
        try:
            self.send_data(200, self.server.app.state())
        except sqlite3.Error:
            self.send_data(503, {})

    def do_POST(self):
        if not self.allowed():
            return self.send_data(403, {})
        if self.path != "/api/decision":
            return self.send_data(404, {})
        if not self.authorized(self.server.app.key):
            return self.send_data(401, {})
        lengths = self.headers.get_all("Content-Length", [])
        if (self.headers.get_content_type() != "application/json"
                or "Transfer-Encoding" in self.headers or len(lengths) != 1
                or not re.fullmatch(r"[0-9]{1,4}", lengths[0]) or int(lengths[0]) > 1024):
            return self.send_data(400, {})
        try:
            raw = self.rfile.read(int(lengths[0]))
            if len(raw) != int(lengths[0]):
                raise ValueError
            result = self.server.app.change(json.loads(raw))
            self.send_data(200, {"result": result})
        except Conflict:
            self.send_data(409, {})
        except (ValueError, TypeError, RecursionError):
            self.send_data(400, {})
        except sqlite3.Error:
            self.send_data(503, {})


def start_console(policy, key):
    server = Server(("0.0.0.0", 8787), ConsoleHandler, Console(policy, key))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    event("console_ready")
    return server
