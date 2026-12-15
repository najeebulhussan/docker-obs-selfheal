"""Read-only smoke probe. Pipe into the listener container on a fresh stack."""

import json
import sys
import time
from urllib.parse import urlencode
from urllib.request import urlopen

phase = sys.argv[1]


def get(url, **params):
    query = "?" + urlencode(params) if params else ""
    with urlopen(url + query, timeout=4) as response:
        return response.read().decode()


def query(expr):
    answer = json.loads(get("http://prometheus:9090/api/v1/query", query=expr))
    return [float(row["value"][1]) for row in answer["data"]["result"]]


def check():
    assert query('sum(up)') == [5], "waiting for five scrape targets"
    assert query("selfheal_active") == [1], "expected active listener"
    assert query("demo_healthy") == [1], "waiting for demo recovery"
    get("http://alertmanager:9093/-/ready")
    get("http://loki:3100/ready")
    if phase == "after":
        assert query("demo_archive_eligible_bytes") == [0], "archives still present"
        assert query("demo_key_age_seconds < bool 600") == [1], "key not replaced"
        for action, outcome in (("prune", "applied"), ("rotate", "applied"), ("restart", "requested")):
            for label in (outcome, "resolved"):
                expr = f'selfheal_decisions_total{{action="{action}",result="{label}"}}'
                assert query(expr) == [1], "waiting for " + expr
        assert not query('ALERTS{scope="lab",alertstate="firing"}'), "lab still firing"
        logs = json.loads(get("http://loki:3100/loki/api/v1/query_range",
                              query='{job="listener"} |= "decision"', limit=50))
        assert logs["data"]["result"], "waiting for decision logs in Loki"


end = time.monotonic() + 150
while True:
    try:
        check()
        print(f"Stack check passed ({phase})")
        break
    except (AssertionError, OSError, ValueError) as exc:
        if time.monotonic() > end:
            raise
        print(str(exc), flush=True)
        time.sleep(3)
