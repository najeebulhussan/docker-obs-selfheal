"""Exercise the real incident pipeline on a fresh, disposable Compose project."""

import base64
import json
import os
import subprocess
import time
from pathlib import Path
from urllib.request import Request, urlopen


def compose(*args):
    return subprocess.check_output(["docker", "compose", *args], text=True).strip()


def run_probe(phase):
    probe = Path(__file__).with_name("probe.py").read_text(encoding="utf-8")
    subprocess.run(
        ["docker", "compose", "exec", "-T", "listener", "python", "-", phase],
        input=probe, text=True, check=True,
    )


def restarts():
    container = compose("ps", "-q", "demo")
    return int(subprocess.check_output(["docker", "inspect", "-f", "{{.RestartCount}}", container]))


def grafana():
    address = compose("port", "grafana", "3000")
    assert address.startswith("127.0.0.1:")
    key = compose("exec", "-T", "grafana", "cat", "/run/grafana/key")
    basic = base64.b64encode(("admin:" + key).encode()).decode()

    def get(path):
        req = Request(f"http://{address}{path}", headers={"Authorization": "Basic " + basic})
        with urlopen(req, timeout=5) as response:
            return json.load(response)

    deadline = time.monotonic() + 60
    while True:
        try:
            dashboard = get("/apis/dashboard.grafana.app/v1/namespaces/default/dashboards/selfheal")
            assert dashboard["spec"]["title"] == "Incident response"
            fleet = get("/apis/dashboard.grafana.app/v1/namespaces/default/dashboards/service-recovery")
            assert fleet["spec"]["title"] == "Service recovery"
            assert len(fleet["spec"]["panels"]) == 9
            for uid in ("metrics", "logs"):
                assert get(f"/api/datasources/uid/{uid}/health")["status"] == "OK", uid
            panels = dashboard["spec"]["panels"] + fleet["spec"]["panels"]
            checks = Path(__file__).with_name("panels.py").read_text(encoding="utf-8")
            subprocess.run(
                ["docker", "compose", "exec", "-T", "listener", "python", "-c", checks],
                text=True, check=True, input=json.dumps(panels),
            )
            print("Verified Grafana login, both dashboards and both data sources")
            return
        except (OSError, AssertionError, KeyError) as exc:
            if time.monotonic() >= deadline:
                raise
            print("Waiting for Grafana:", exc)
            time.sleep(3)


def main():
    compose("exec", "-T", "prometheus", "promtool", "check", "config", "/etc/prometheus/prometheus.yml")
    compose("exec", "-T", "alertmanager", "amtool", "check-config", "/etc/alertmanager/alertmanager.yml")
    run_probe("before")
    grafana()
    before = restarts()
    start = time.monotonic()
    print(compose("exec", "-T", "demo", "python", "-m", "selfheal.inject", "all"))
    run_probe("after")
    assert restarts() == before + 1, "expected exactly one Docker restart"
    elapsed = time.monotonic() - start
    report = compose("exec", "-T", "listener", "python", "-m", "selfheal.status")
    assert "restart requested" in report and "healthy" in report
    print(report)
    print(f"Verified restart, cleanup, rotation, resolved alerts and decision logs in {elapsed:.1f}s")
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as out:
            out.write("## Incident drill passed\n\n")
            out.write(f"All three repairs verified in **{elapsed:.1f}s** including alert resolution. ")
            out.write("Docker restarted the demo exactly once. Loki received decision events.\n\n")
            out.write(f"~~~text\n{report}\n~~~\n")


if __name__ == "__main__":
    main()
