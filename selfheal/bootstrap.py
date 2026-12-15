"""One-shot initialization for the named volumes mounted by Compose."""

import os
from pathlib import Path

from .common import replace_secret, secret


def initialize(root):
    # A separate volume for each recipient pair. Consumers get read-only mounts.
    for name in ("webhook", "control", "grafana", "operator"):
        folder = root / name
        folder.chmod(0o755)
        key = folder / "key"
        if not key.exists():
            replace_secret(key, 0o444)
        secret(key)

    for name, uid in {
        "loki": 10001,
        "state": 10002,
        "listener-logs": 10002,
        "demo": 10003,
        "demo-logs": 10003,
        "alloy": 10004,
    }.items():
        path = root / name
        os.chown(path, uid, uid)
        path.chmod(0o755 if name.endswith("-logs") else 0o700)


if __name__ == "__main__":
    initialize(Path("/init"))
    for channel in Path("/channels").glob("*"):
        # Each named volume is writable by just its workload after bootstrap.
        channel.chmod(0o733)
