"""Compare automatic, manual and observe modes under simultaneous faults."""

import json
import os
import subprocess
import time

from smoke import compose, run_probe
from console_smoke import approve_pending, check_login, request


def counters():
    result = {}
    for service in ("catalog", "reports", "billing"):
        cid = compose("ps", "-q", service)
        count = subprocess.check_output(["docker", "inspect", "-f", "{{.RestartCount}}", cid])
        result[service] = (cid, int(count))
    return result


def fleet(view):
    return json.loads(compose("exec", "-T", "listener", "python", "-m", "selfheal.fleet",
                              view, "--json"))


def check(phase):
    rows = {row["name"]: row for row in fleet("plan")}
    print(phase, rows)
    assert set(rows) == {"catalog", "reports", "billing"}
    assert rows["reports"]["mode"] == "observe"
    assert rows["billing"]["mode"] == "manual"
    assert rows["billing"]["health"] == 1
    assert rows["catalog"]["mode"] == "active"
    assert rows["catalog"]["health"] == 1
    if phase == "initial":
        assert rows["reports"]["health"] == 1
        return
    assert rows["reports"]["health"] == 0 and rows["reports"]["attempts"] == 0
    assert rows["catalog"]["last"] == "verified" and rows["catalog"]["attempts"] == 1
    history = fleet("history")
    assert len(history) == 2 and {r["service"] for r in history} == {"catalog", "billing"}
    assert all(r["result"] == "verified" for r in history)
    if phase == "fault":
        log = compose("logs", "--no-color", "listener")
        assert '"service":"reports","result":"observe"' in log, "waiting for observe decision"
        assert '"service":"catalog","result":"resolved"' in log, "waiting for resolution"


def wait_for(phase):
    end = time.monotonic() + 120
    while True:
        try:
            check(phase)
            return
        except (AssertionError, subprocess.CalledProcessError) as exc:
            if time.monotonic() > end:
                raise
            print(str(exc))
            time.sleep(3)


if __name__ == "__main__":
    run_probe("before")
    wait_for("initial")
    check_login()
    before = counters()
    start = time.monotonic()
    for name in before:
        compose("exec", "-T", name, "python3", "-c",
                "from pathlib import Path; Path('/tmp/shop-fault').touch()")
    approve_pending()
    wait_for("fault")
    elapsed = time.monotonic() - start
    report = compose("exec", "-T", "listener", "python", "-m", "selfheal.fleet")
    print(report)
    compose("restart", "listener")
    wait_for("persistence")
    records = request("/api/state")["incidents"]
    attempts = {r["service"]: r for r in records if r["action"] == "restart"}
    assert attempts["catalog"]["state"] == "verified"
    assert attempts["reports"]["state"] == "observe"
    assert attempts["billing"]["state"] == "verified"
    steps = [e["step"] for e in attempts["billing"]["events"]]
    assert steps == ["waiting", "approved", "dispatching", "requested", "verified"], steps
    print("Verified durable approval timeline after listener restart")
    after = counters()
    assert before["reports"] == after["reports"], "observer service restarted"
    cid, count = before["billing"]
    assert after["billing"] == (cid, count + 1), "expected exactly one approved restart"
    cid, count = before["catalog"]
    assert after["catalog"] == (cid, count + 1), "expected one in-place restart"
    print(f"Verified isolated restart, observe mode and durable history. Drill took {elapsed:.1f}s.")
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as out:
            out.write(f"## Service drill passed in {elapsed:.1f}s\n\n")
            out.write("Catalog restarted automatically. Billing restarted after approval. Reports stayed degraded. The listener retained the result.\n\n")
            out.write(f"~~~text\n{report}\n~~~\n")
