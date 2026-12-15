# Operator console

Start the base stack with `docker compose up -d --build`. To exercise manual approvals, start the [three-service example](services.md) instead. Use a private terminal to retrieve the generated operator key.

~~~sh
docker compose exec listener cat /run/operator/key
~~~

Open [the local console](http://127.0.0.1:8787) and enter the key. The console accepts connections using localhost or 127.0.0.1. Change `CONSOLE_PORT` in the project-local `.env` to resolve a port conflict. The Grafana login and the two internal keys are independent.

## Respond to an incident

1. Check **Recovery map** for the Prometheus and Alertmanager scrape states, listener and up to four services. The map shows the configured response flow. Node status comes from the latest metrics and guard checks. Open **Services** to see the full inventory.
2. Open **Approval queue** to review a manual request. Compare the service name, fault time and timeline. The operator can approve one restart or deny it. Approving a request is disruptive to that service.
3. The listener repeats eligibility and budget checks. The service guard independently verifies the current process identity and HTTP failure before terminating the app. A changed or expired request returns a conflict. Refresh and inspect the latest record before taking further action.
4. Look for **Verified** after the process changes and two checks succeed. **Requested** means the restart was accepted. **Uncertain** means the response could not be confirmed. **Timeout** calls for manual inspection.
5. Select **Details** in the incident list to download a Markdown report. **Export report** includes the latest service status and up to 100 recent records, with outstanding requests first. List filters only affect the on-screen view. All times use UTC.

A manual request expires ten minutes after queuing. Recovery, a changed process, an interrupted health-check sequence, maintenance or a listener restart invalidates a pending approval. Denied requests are remembered for that incident. Global observe mode blocks automatic and manually approved restarts.

## Maintenance

Choose **Maintenance**, select a service, and pause new decisions for 15, 30, 60 or 120 minutes. Pause cancels outstanding approvals. The window is stored in SQLite, survives a listener restart and can be ended early with **Resume**. Health probes, alert notifications, in-flight repairs and verification continue. Docker restart policies still apply. If a failure continues, another notification can lead to action after the window ends.

## Scope and data

- The console and the webhook listener use distinct ports and credentials. The console exposes no shell, arbitrary URL, file browser or unrestricted restart button.
- The base demo supports monitoring, reporting and maintenance. Manual review is specific to enrolled services with `mode = "manual"`. The sample billing app demonstrates this policy.
- Activity is recorded locally in SQLite and emitted to the existing event log. The incident journal retains seven days. Report files remain wherever the operator saves them. This single-operator console cannot attribute actions to individual people sharing the same key.
- The browser holds the key in memory for the tab. Use **Lock console** when finished, clear the clipboard and avoid shared terminals. Keep the UI on a trusted host. Do not publish the HTTP port to other hosts.
- If the console loses its connection it marks the snapshot disconnected and blocks changes until a successful refresh. Grafana and Loki remain available for investigation.

## Try the offline walkthrough

Build an isolated synthetic walkthrough with Python 3.11 or newer. Open the resulting HTML in a modern browser. No service credentials or Docker installation are required. Actions change only the in-memory example and reset on reload.

~~~sh
python3 tools/preview.py /tmp/selfheal-demo.html
~~~

To run the optional UI regression suite, install Playwright in a development virtual environment, install Chromium with `python -m playwright install chromium` and run `python tests/ui.py`. The deployed listener uses only the Python standard library.
