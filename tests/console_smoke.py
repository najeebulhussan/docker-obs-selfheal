"""Exercise operator authentication, maintenance and real approved restarts."""

import json
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from smoke import compose


def port():
    address = compose("port", "listener", "8787")
    assert address.startswith("127.0.0.1:")
    return "http://" + address


def request(path, data=None, expected=200, auth=True):
    origin = port()
    headers = {"Content-Type": "application/json", "Origin": origin}
    if auth:
        headers["Authorization"] = "Bearer " + compose(
            "exec", "-T", "listener", "cat", "/run/operator/key"
        )
    req = Request(origin + path, None if data is None else json.dumps(data).encode(), headers)
    try:
        with urlopen(req, timeout=10) as response:
            assert response.status == expected
            return json.load(response)
    except HTTPError as exc:
        assert exc.code == expected, (path, exc.code)
        if expected == 200:
            raise


def check_login():
    for path in ["/", "/app.css", "/app.js"]:
        with urlopen(port() + path, timeout=5) as response:
            assert response.status == 200 and len(response.read()) > 1000
            assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    request("/api/state", expected=401, auth=False)
    body = {"action": "maintenance", "service": "demo", "minutes": 15}
    request("/api/decision", body)
    assert request("/api/state")["services"][0]["until"]
    request("/api/decision", {**body, "minutes": 0})
    assert request("/api/state")["services"][0]["until"] is None
    print("Verified operator authentication, assets, maintenance and resume")


def approve_pending():
    deadline = time.monotonic() + 100
    while time.monotonic() < deadline:
        data = request("/api/state")
        waiting = [r for r in data["incidents"] if r["state"] == "waiting"]
        if waiting:
            assert len(waiting) == 1 and waiting[0]["service"] == "billing"
            body = {"action": "approve", "id": waiting[0]["id"]}
            assert request("/api/decision", body)["result"] == "requested"
            request("/api/decision", body, expected=409)
            print("Verified approved billing restart and rejected duplicate approval")
            return
        time.sleep(2)
    raise AssertionError("Manual restart never queued")
