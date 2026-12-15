"""Exercise the real incident pipeline on a fresh, disposable Compose project."""

import base64
import json
import subprocess
from pathlib import Path
from urllib.request import Request, urlopen


def compose(*args, stdin=None):
    return subprocess.check_output(["docker", "compose", *args], input=stdin, text=True).strip()


def restarts():
    container = compose("ps", "-q", "demo")
    return int(subprocess.check_output(["docker", "inspect", "-f", "{{.RestartCount}}", container]))


def grafana():
    address = compose("port", "grafana", "3000")
    assert address.startswith("127.0.0.1:")
    key = compose("exec", "-T", "grafana", "cat", "/run/grafana/key")
    basic = base64.b64encode(("admin:" + key).encode()).decode()
    req = Request(f"http://{address}/apis/dashboard.grafana.app/v1/namespaces/default/dashboards/selfheal",
                  headers={"Authorization": "Basic " + basic})
    with urlopen(req, timeout=5) as response:
        assert json.load(response)["spec"]["title"] == "Incident response"
    print("Verified Grafana login and provisioned dashboard")


def main():
    probe = Path(__file__).with_name("probe.py").read_text()
    compose("exec", "-T", "prometheus", "promtool", "check", "config", "/etc/prometheus/prometheus.yml")
    compose("exec", "-T", "alertmanager", "amtool", "check-config", "/etc/alertmanager/alertmanager.yml")
    print(compose("exec", "-T", "listener", "python", "-", "before", stdin=probe))
    grafana()
    before = restarts()
    print(compose("exec", "-T", "demo", "python", "-m", "selfheal.inject", "all"))
    print(compose("exec", "-T", "listener", "python", "-", "after", stdin=probe))
    assert restarts() == before + 1, "expected exactly one Docker restart"
    print("Verified restart, cleanup, rotation, resolved alerts and decision logs")


if __name__ == "__main__":
    main()
