"""Local runbooks. No paths, executable names or arguments come from alerts."""

import os
import re
import stat
import time
from pathlib import Path
from threading import Lock

from .common import event, replace_secret

ROOT = Path("/data")
DAY = 86400
ARCHIVE_LIMIT = 1024 * 1024
MAX_FILES = 32
KEY_LIFETIME = 30 * DAY
ARCHIVE = re.compile(r"access-[0-9]{8}-[0-9]{2}\.log")


class Workload:
    def __init__(self, root, token):
        self.token = token
        self.lock = Lock()
        self.started = time.time()
        self.archives = root / "archive"
        self.archives.mkdir(exist_ok=True)
        self.unhealthy = root / "unhealthy"
        self.key = root / "api.key"
        if not self.key.exists():
            replace_secret(self.key)
        # The health fault models a process-local failure cleared on boot.
        self.unhealthy.unlink(missing_ok=True)

    def eligible(self):
        cutoff = time.time() - DAY
        with os.scandir(self.archives) as entries:
            for item in entries:
                if not ARCHIVE.fullmatch(item.name):
                    continue
                info = item.stat(follow_symlinks=False)
                if stat.S_ISREG(info.st_mode) and info.st_mtime < cutoff:
                    yield info.st_mtime, Path(item.path), info.st_size

    def key_age(self):
        return max(0, time.time() - self.key.stat().st_mtime)

    def metrics(self):
        with self.lock:
            size = sum(size for _, _, size in self.eligible())
            return (
                f"demo_healthy {int(not self.unhealthy.exists())}\n"
                f"demo_process_start_time_seconds {self.started}\n"
                f"demo_archive_eligible_bytes {size}\n"
                f"demo_key_age_seconds {self.key_age()}\n"
            )

    def repair(self, action):
        with self.lock:
            if action == "restart" and self.unhealthy.exists():
                event("restart_requested")
                return 202
            if action == "prune":
                files = sorted(self.eligible())
                if sum(size for _, _, size in files) > ARCHIVE_LIMIT:
                    selected = files[:MAX_FILES]
                    for _, path, _ in selected:
                        path.unlink()
                    event("pruned", files=len(selected), bytes=sum(f[2] for f in selected))
                    return 200
            if action == "rotate" and self.key_age() > KEY_LIFETIME:
                replace_secret(self.key)
                event("key_rotated")
                return 200
            return 204  # Condition has cleared since the scrape.
