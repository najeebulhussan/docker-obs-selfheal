"""Standalone supervisor for one foreground process, mounted read-only by Compose."""

import argparse
import fcntl
import http.client
import json
import os
import secrets
import signal
import socket
import subprocess
import sys
from pathlib import Path

CHANNEL = Path("/run/selfheal")


def probe(port, path):
    """Only an explicit 5xx is actionable. Transport errors need an operator."""
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        client.request("GET", path, headers={"Connection": "close"})
        code = client.getresponse().status
        if 200 <= code < 300:
            return 1
        if 500 <= code < 600:
            return 0
    except (OSError, http.client.HTTPException):
        pass
    finally:
        client.close()
    return -1


def serve(channel, port, path, active, command):
    boot = secrets.token_hex(16)
    endpoint = channel / "guard.sock"
    stopping = False

    def stop(*_):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    with (channel / "owner.lock").open("a") as lock, socket.socket(socket.AF_UNIX) as server:
        # One endpoint per service. Refuse to compete with another live replica.
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        endpoint.unlink(missing_ok=True)
        server.bind(str(endpoint))
        endpoint.chmod(0o666)
        server.listen(4)
        server.settimeout(0.25)
        child = subprocess.Popen(command, start_new_session=True)
        try:
            while not stopping and child.poll() is None:
                try:
                    client, _ = server.accept()
                except TimeoutError:
                    continue
                with client:
                    client.settimeout(1)
                    try:
                        with client.makefile("rb") as stream:
                            request = stream.readline(80)
                        match = request == f"restart {boot}\n".encode()
                        if request != b"check\n" and not (active and match):
                            continue
                        health = probe(port, path)
                        accepted = match and health == 0 and child.poll() is None
                        reply = {"health": health, "boot": boot, "accepted": accepted}
                        client.sendall(json.dumps(reply).encode() + b"\n")
                        if accepted:
                            stop()
                    except OSError:
                        continue
        finally:
            endpoint.unlink(missing_ok=True)
            if child.poll() is None:
                try:
                    os.killpg(child.pid, signal.SIGTERM)
                    child.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                child.wait()
    return 0 if stopping else child.returncode


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--port", type=int, required=True)
    cli.add_argument("--path", default="/healthz")
    cli.add_argument("--active", action="store_true")
    cli.add_argument("command", nargs=argparse.REMAINDER)
    opts = cli.parse_args()
    argv = opts.command[1:] if opts.command[:1] == ["--"] else opts.command
    if not argv or not 0 < opts.port < 65536 or not opts.path.startswith("/"):
        cli.error("provide a local HTTP port, health path and a foreground command")
    sys.exit(serve(CHANNEL, opts.port, opts.path, opts.active, argv))
