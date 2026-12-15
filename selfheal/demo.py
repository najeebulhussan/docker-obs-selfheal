"""Opt-in workload that can recycle itself without access to the Docker daemon."""

from .actions import ROOT, Workload
from .common import Handler, Server, configure_log, event, secret

ROUTES = {"/repair/" + name: name for name in ("restart", "prune", "rotate")}


class DemoHandler(Handler):
    def do_GET(self):
        app = self.server.app
        if self.path == "/metrics":
            return self.reply(200, app.metrics(), metrics=True)
        if self.path == "/healthz":
            return self.reply(503 if app.unhealthy.exists() else 200)
        if self.path == "/private":
            return self.reply(200 if self.authorized(secret(app.key)) else 401)
        self.reply(404)

    def do_POST(self):
        if self.path not in ROUTES:
            return self.reply(404)
        if not self.authorized(self.server.app.token):
            return self.reply(401)
        try:
            code = self.server.app.repair(ROUTES[self.path])
        except OSError:
            event("repair_error")
            return self.reply(500)
        try:
            self.reply(code)
        finally:
            if code == 202:
                # Finish the HTTP response before PID 1 exits. Docker starts it again.
                self.server.shutdown()


if __name__ == "__main__":
    configure_log("/logs/events.log")
    workload = Workload(ROOT, secret("/run/control/key"))
    with Server(("0.0.0.0", 8080), DemoHandler, workload) as server:
        event("ready", service="demo")
        server.serve_forever(poll_interval=0.2)
