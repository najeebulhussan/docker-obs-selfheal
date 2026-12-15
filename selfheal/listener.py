"""Authenticated webhook receiver. No dynamic command execution or redirects."""

import http.client
import json
import os
import sqlite3
from functools import partial

from .common import Handler, Server, configure_log, event, secret
from .fleet import Fleet
from .console import start_console
from .policy import Policy, parse

MAX_BODY = 128 * 1024


def dispatch(action, *, token, address=("demo", 8080)):
    connection = http.client.HTTPConnection(*address, timeout=2)
    try:
        connection.request(
            "POST", "/repair/" + action, body=b"",
            headers={"Authorization": "Bearer " + token},
        )
        status = connection.getresponse().status
        return {200: "applied", 202: "requested", 204: "cleared"}.get(status, "error")
    except (OSError, http.client.HTTPException):
        return "error"
    finally:
        connection.close()


class Listener(Handler):
    def do_GET(self):
        if self.path == "/healthz":
            return self.reply(200, "ready\n")
        if self.path == "/fleet" and self.client_address[0] == "127.0.0.1" and self.server.app.fleet:
            return self.reply(200, json.dumps(self.server.app.fleet.report()))
        if self.path == "/metrics":
            return self.reply(200, self.server.app.metrics(), metrics=True)
        self.reply(404)

    def do_POST(self):
        if self.path != "/alerts":
            return self.reply(404)
        if not self.authorized(self.server.token):
            return self.reply(401)
        if self.headers.get_content_type() != "application/json":
            return self.reply(415)
        lengths = self.headers.get_all("Content-Length", [])
        if "Transfer-Encoding" in self.headers or len(lengths) != 1 or not lengths[0].isdigit():
            return self.reply(400)
        if len(lengths[0]) > 6 or not lengths[0].isascii() or int(lengths[0]) > MAX_BODY:
            return self.reply(413)
        try:
            size = int(lengths[0])
            raw = self.rfile.read(size)
            if len(raw) != size:
                return self.reply(400)
            fleet = self.server.app.fleet
            batch = parse(json.loads(raw), fleet.registry if fleet else ())
        except (ValueError, RecursionError, OverflowError):
            return self.reply(400)
        try:
            self.reply(self.server.app.process(batch))
        except sqlite3.Error:
            event("state_error")
            self.reply(503)


if __name__ == "__main__":
    configure_log("/logs/events.log")
    send = partial(dispatch, token=secret("/run/control/key"))
    mode = os.getenv("HEAL_MODE", "observe")
    fleet = Fleet("/state/fleet.sqlite", json.loads(os.getenv("HEAL_SERVICES", "{}")), mode)
    policy = Policy("/state/attempts.sqlite", send, mode, fleet=fleet)
    fleet.start()
    start_console(policy, secret("/run/operator/key"))
    with Server(("0.0.0.0", 8081), Listener, policy) as server:
        server.token = secret("/run/webhook/key")
        event("ready", service="listener", mode=mode)
        server.serve_forever()
