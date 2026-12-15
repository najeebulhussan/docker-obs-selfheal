"""Print a read-only snapshot from the last successful Prometheus evaluation."""

import json
import sys
from urllib.parse import urlencode
from urllib.request import urlopen

QUERY = (
    '{__name__=~"up|demo_healthy|demo_key_age_seconds|demo_archive_eligible_bytes|'
    'demo_process_start_time_seconds|selfheal_active|selfheal_decisions_total|ALERTS"}'
)


def snapshot():
    url = "http://prometheus:9090/api/v1/query?" + urlencode({"query": QUERY})
    with urlopen(url, timeout=4) as response:
        return json.load(response)["data"]["result"]


def format_report(rows):
    gauges, targets, decisions, alerts = {}, {}, [], []
    timestamp = 0
    for row in rows:
        labels = row["metric"]
        name = labels["__name__"]
        timestamp, raw = row["value"]
        value = float(raw)
        if name == "up":
            targets[labels["job"]] = value
        elif name == "selfheal_decisions_total":
            if value:
                decisions.append(f'{labels["action"]} {labels["result"]} × {value:g}')
        elif name == "ALERTS":
            alerts.append(f'{labels["alertname"]} ({labels["alertstate"]})')
        else:
            gauges[name] = value

    lines = ["Scrapes    " + "   ".join(
        f"{name} {'up' if value else 'DOWN'}" for name, value in sorted(targets.items())
    )]
    if targets.get("listener") and "selfheal_active" in gauges:
        mode = "active" if gauges["selfheal_active"] else "observe"
        lines.append(f"Listener   {mode}")
    if targets.get("demo") and "demo_healthy" in gauges:
        health = "healthy" if gauges["demo_healthy"] else "DEGRADED"
        uptime = timestamp - gauges["demo_process_start_time_seconds"]
        lines.append(f"Demo       {health}   uptime {uptime:.0f}s")
        lines.append(f'Archives   {gauges["demo_archive_eligible_bytes"]:,.0f} eligible bytes')
        lines.append(f'API key    age {gauges["demo_key_age_seconds"]:,.0f}s')
    else:
        lines.append("Demo       no fresh health data")
    lines.append("Alerts     " + (", ".join(sorted(alerts)) or "none reported"))
    lines.append("Decisions  " + (", ".join(sorted(decisions)) or "none reported"))
    return "\n".join(lines)


if __name__ == "__main__":
    try:
        print(format_report(snapshot()))
    except (OSError, KeyError, ValueError):
        sys.exit("Metrics unavailable. Check the Prometheus container and try again.")
