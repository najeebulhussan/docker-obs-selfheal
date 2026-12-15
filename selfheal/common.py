"""Shared HTTP, secrets and structured logging. Only the internal network uses HTTP."""

import hmac
import json
import logging
import os
import secrets
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOG = logging.getLogger("selfheal")


def configure_log(path):
    LOG.setLevel(logging.INFO)
    LOG.addHandler(logging.StreamHandler())
    LOG.addHandler(RotatingFileHandler(path, maxBytes=1024 * 1024, backupCount=3))


def event(kind, **fields):
    LOG.info(json.dumps({"event": kind, **fields}, separators=(",", ":")))


def replace_secret(path, mode=0o600):
    """Expose only complete keys, including after a crash during rotation."""
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(secrets.token_hex(32).encode("ascii"))
        tmp.flush()
        os.fsync(tmp.fileno())
        os.fchmod(tmp.fileno(), mode)
    os.replace(tmp.name, path)


def secret(path):
    value = Path(path).read_text(encoding="ascii").strip()
    if len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        raise ValueError("Missing or invalid secret material")
    return value


class Server(ThreadingHTTPServer):
    """Bound concurrent connections and idle time in the small internal lab."""

    def __init__(self, address, handler, app):
        self.slots = threading.BoundedSemaphore(16)
        self.app = app
        super().__init__(address, handler)

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        super().process_request(request, address)

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()

    def handle_error(self, request, client_address):
        event("connection_error")


class Handler(BaseHTTPRequestHandler):
    timeout = 5
    server_version = "selfheal"
    sys_version = ""

    def log_message(self, *args):
        # The request line, headers and alert text may contain sensitive data.
        pass

    def authorized(self, token):
        values = self.headers.get_all("Authorization", [])
        return len(values) == 1 and hmac.compare_digest(
            values[0].encode("latin1"), ("Bearer " + token).encode("ascii")
        )

    def reply(self, code, body="", metrics=False):
        data = body.encode("utf-8")
        self.send_response(code)
        mime = "text/plain; version=0.0.4" if metrics else "text/plain"
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)
