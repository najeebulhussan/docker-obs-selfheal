"""Local fault injection. Only a container operator can call this CLI."""

import argparse
import os
import time

from .actions import DAY, KEY_LIFETIME, ROOT


def inject(root, kind):
    if kind in ("prune", "all"):
        for index in range(3):
            path = root / "archive" / f"access-20000101-{index:02}.log"
            with path.open("wb") as stream:
                stream.write(b"synthetic log entry\n" * 25000)
            old = time.time() - 2 * DAY
            os.utime(path, (old, old))
    if kind in ("rotate", "all"):
        old = time.time() - KEY_LIFETIME - DAY
        os.utime(root / "api.key", (old, old))
    if kind in ("restart", "all"):
        (root / "unhealthy").touch()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("fault", choices=("prune", "rotate", "restart", "all"))
    kind = cli.parse_args().fault
    inject(ROOT, kind)
    print("Injected:", kind)
