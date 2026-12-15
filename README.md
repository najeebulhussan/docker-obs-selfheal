# docker-obs-selfheal

[![Incident drill](https://github.com/najeebulhussan/docker-obs-selfheal/actions/workflows/ci.yml/badge.svg)](https://github.com/najeebulhussan/docker-obs-selfheal/actions/workflows/ci.yml)
[![License MIT](https://img.shields.io/badge/license-MIT-24785d)](LICENSE)

**Break a service, watch an alert fire, and verify its recovery in Grafana.** This self-hosted Docker Compose lab runs three incident drills with a Python standard-library webhook receiver. It needs no cloud account, host log directory or Docker socket.

## Quick start

Use Docker with Compose v2 and Linux containers. From a terminal, run

```sh
git clone https://github.com/najeebulhussan/docker-obs-selfheal.git
cd docker-obs-selfheal
docker compose up -d --build
```

## Open the incident console

Get the two independent credentials in a private terminal.

~~~sh
docker compose exec listener cat /run/operator/key
docker compose exec grafana cat /run/grafana/key
~~~

- **[Selfheal console](http://127.0.0.1:8787)** uses the first key. Inspect service status, review restart requests, pause decisions for maintenance and download Markdown incident reports.
- **[Grafana](http://127.0.0.1:3000)** uses the second key as the initial password for **admin**. Check the Incident response and Service recovery dashboards.

The bootstrap container exits after preparing volumes. Wait for **Healthy** and **Active** on the Incident response dashboard before the base drill. The approval queue starts empty. Use the three-service example below to try manual decisions.

**No Docker available?** Run `python3 tools/preview.py selfheal-demo.html` with Python 3.11+ and open the HTML in your browser. This interactive walkthrough uses synthetic data and makes no network requests. [Console guide](docs/console.md)

You can also inspect the latest Prometheus data directly from the terminal.

```sh
docker compose exec listener python -m selfheal.status
```

### Run the incident drill

```sh
docker compose exec demo python -m selfheal.inject all
docker compose logs -f listener demo
```

Watch **Service health** drop while the scrape target is still reachable. The archive size and key age should fall first. The demo then accepts a restart, exits and comes back healthy with a new uptime. Press Ctrl+C to stop following the logs. The stack stays running.

| Replace `all` with | Fault introduced | Guarded repair | Evidence of recovery |
|---|---|---|---|
| `prune` | Three synthetic, backdated archives | Delete up to 32 matching archives when eligible data exceeds 1 MiB for 10 seconds | Eligible bytes return to zero |
| `rotate` | Set the lab key age to 31 days | Atomically replace the demo API key after 10 seconds above 30 days | Key age resets and the old key loses access |
| `restart` | Fail the health endpoint while keeping metrics available | After 15 seconds, ask the demo to exit so Docker restarts it | Uptime resets and health recovers |

Allow a minute for scraping, alert delivery and resolution. Wait at least 60 seconds between drills of the same type. A repeated or delayed notification can be suppressed. The [operator guide](docs/operations.md) covers observe mode, troubleshooting and repeat tests.

The [first recorded drill](https://github.com/najeebulhussan/docker-obs-selfheal/actions/runs/49438107158) took about 39 seconds from injection to the final checks on a GitHub-hosted runner. This includes waiting for resolved alerts and log ingestion. Startup time is separate.

## Bring your own services

The optional supervisor supports up to 12 single-replica Linux services with Python 3.11+ in each image. It runs the existing foreground command without changing application source. Each service gets a private Unix socket and a separate response policy.

| Example service | Policy | Expected behavior on sustained HTTP 503 |
|---|---|---|
| catalog | Active | One automatic restart, followed by two healthy probes |
| billing | Manual | One restart only after the operator approves the current incident |
| reports | Observe | Stays degraded for operator review |

~~~sh
python3 -m selfheal.onboard examples/services.toml --plan
python3 -m selfheal.onboard examples/services.toml -o compose.services.json
docker compose -f compose.yaml -f examples/apps.yaml -f compose.services.json up -d --build
~~~

[Run the three-service drill](docs/services.md) · [Review and export an incident](docs/console.md)

## How recovery works

```mermaid
flowchart TD
  D["Demo service"] -->|"Health, key age and archive size"| P["Prometheus"]
  P -->|"Sustained faults"| A["Alertmanager"]
  A -->|"Authenticated webhook"| W["Python listener"]
  W -->|"Fixed action after policy checks"| D
  W -->|"Decisions"| P
  W -->|"Audit events"| F["Grafana Alloy"]
  D -->|"Service events"| F
  F --> L["Loki"]
  L -->|"Logs"| G["Grafana"]
  P -->|"Metrics"| G
```

- **Prometheus** evaluates [alert rules](config/rules.yml) every five seconds. A failed scrape is an operator alert, with no automatic restart.
- **Alertmanager** routes the three demo alerts and eligible service alerts to the [listener](selfheal/listener.py). Each item in a batch is validated independently before any action runs.
- **The listener** records attempts in SQLite. It suppresses duplicate incidents and enforces a separate cooldown per action across restarts.
- **The demo** checks its current state before applying a [runbook](selfheal/actions.py). A restart acknowledgment means the request was accepted. Health and uptime establish whether recovery succeeded.
- **Grafana** presents a provisioned [nine-panel dashboard](config/grafana/dashboards/overview.json) with metrics and a Loki incident timeline. A second dashboard, **Service recovery**, shows enrolled workloads, restart limits and measured recovery time.

## Safety and scope

The base Compose stack can change only the bundled demo and its named volume. Additional services require an explicit overlay. Active services can restart automatically. Manual services require an individual approval. To record decisions without applying them, put `HEAL_MODE=observe` in a local `.env` before starting. Grafana and the console bind to `127.0.0.1`. The internal services assume a trusted single Docker host.

Production workloads need their own recovery contract, identity controls and escalation path. See the [trust boundaries and adoption checklist](SECURITY.md) before extending this lab.

## Test and stop

Run the Python tests without Docker or extra packages using Python 3.11 or newer.

```sh
python3 -m unittest discover -s tests -v
```

[GitHub Actions](.github/workflows/ci.yml) also starts a fresh stack, tests the rules with promtool, and checks the real restart count, key age, archive cleanup, resolved alerts, Grafana dashboards and Loki logs. A second job faults three services, checks the restart count on each, rejects duplicate approvals and restarts the listener to verify its stored history. A browser job exercises the offline walkthrough at five screen widths.

```sh
docker compose down
```

This keeps data and credentials for the next run. See [operations](docs/operations.md#reset-a-disposable-lab) for a full reset.

[MIT](LICENSE) · [Operator guide](docs/operations.md) · [Security](SECURITY.md)
