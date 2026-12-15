"""Execute each provisioned query against the running Prometheus and Loki APIs."""

import json
import sys
from urllib.parse import urlencode
from urllib.request import urlopen

count = 0
for panel in json.load(sys.stdin):
    for query in panel["targets"]:
        source = panel["datasource"]["uid"]
        params = {"query": query["expr"]}
        if source == "metrics":
            path = "http://prometheus:9090/api/v1/query"
        elif source == "logs":
            path = "http://loki:3100/loki/api/v1/query_range"
            params["limit"] = 5
        else:
            raise ValueError("Unrecognized data source")
        print("Checking", panel["title"], flush=True)
        with urlopen(path + "?" + urlencode(params), timeout=8) as response:
            assert json.load(response)["status"] == "success"
        count += 1
assert count == 18
print(f"Verified {count} live panel queries")
