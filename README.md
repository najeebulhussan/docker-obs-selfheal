# docker-obs-selfheal

[![Incident drill](https://github.com/najeebulhussan/docker-obs-selfheal/actions/workflows/ci.yml/badge.svg)](https://github.com/najeebulhussan/docker-obs-selfheal/actions/workflows/ci.yml)
[![License MIT](https://img.shields.io/badge/license-MIT-24785d)](LICENSE)

**Break a service, watch an alert fire, and verify its recovery in Grafana.** This self-hosted Docker Compose lab runs three incident drills with a Python standard-library webhook receiver. It needs no cloud account, host log directory or Docker socket.

## Bring your own services

The optional service supervisor supports up to 12 independent, single-replica Linux services with Python 3.11+ available in each image. No changes to application source are needed. A separate monitoring mode for each service lets you watch one service and recover another.

Preview the included two-service example with Python 3.11+.

```sh
python3 -m selfheal.onboard examples/services.toml --plan
```

In the [two-service CI drill](https://github.com/najeebulhussan/docker-obs-selfheal/actions/runs/49440287711/job/152187681445), both endpoints returned HTTP 503. The listener restarted only the active service. GitHub Actions verified the restart counts and confirmed that the decision history survived a listener restart.

| Service | Policy | Container restarts | Result |
|---|---|---:|---|
| catalog | Active | 1 | Healthy with a new process and two successful probes |
| reports | Observe | 0 | Remained degraded for operator review |

[Run the two-service drill and connect your own app](docs/services.md)

## Quick start

Use Docker with Compose v2 and Linux containers. From a terminal, run

```sh
git clone https://github.com/najeebulhussan/docker-obs-selfheal.git
cd docker-obs-selfheal
docker compose up -d --build
```

Get the generated initial password in a private terminal.

```sh
docker compose exec grafana cat /run/grafana/key
```

Open [Grafana on localhost](http://127.0.0.1:3000), sign in as **admin** and wait for **Healthy** and **Active** on the Incident response dashboard. The bootstrap container exits successfully after preparing the volumes. First startup includes image downloads.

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

The base Compose stack can change only the bundled demo and its named volume. Additional services require an explicit overlay. Only services configured as active can receive a restart request. To record decisions without applying them, put `HEAL_MODE=observe` in a local `.env` before starting. Only Grafana is published, bound to `127.0.0.1`. The internal services assume a trusted single Docker host.

Production workloads need their own recovery contract, identity controls and escalation path. See the [trust boundaries and adoption checklist](SECURITY.md) before extending this lab.

## Test and stop

Run the Python tests without Docker or extra packages using Python 3.11 or newer.

```sh
python3 -m unittest discover -s tests -v
```

[GitHub Actions](.github/workflows/ci.yml) also starts a fresh stack, tests the rules with promtool, and checks the real restart count, key age, archive cleanup, resolved alerts, Grafana dashboards and Loki logs. A separate job fails two services simultaneously, checks the restart count on each and restarts the listener to verify its stored history.

```sh
docker compose down
```

This keeps data and credentials for the next run. See [operations](docs/operations.md#reset-a-disposable-lab) for a full reset.

[MIT](LICENSE) · [Operator guide](docs/operations.md) · [Security](SECURITY.md)
