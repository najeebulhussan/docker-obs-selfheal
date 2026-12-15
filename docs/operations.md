# Operator guide

This guide covers the base stack. For additional containers, use the [service guide](services.md).

## Before the first drill

Use a trusted Docker host with Linux containers, Compose v2 and an available local port. Add `GRAFANA_PORT=3300` to a project-local `.env` to use port 3300 instead of 3000. The default project name is `docker-obs-selfheal`. Use a unique Compose project name and port for each simultaneous copy.

```sh
docker compose up -d --build
docker compose ps -a
docker compose exec listener python -m selfheal.status
```

Expect one completed bootstrap job and seven running services. Allow time for all five Prometheus targets to appear. For the operator UI, see the [console guide](console.md). Grafana sign-in uses **admin** and the password from `docker compose exec grafana cat /run/grafana/key`. Grafana stores subsequent password changes in its database. The file holds only the initial value.

## Preview without repairs

1. Set `HEAL_MODE=observe` in `.env`. Use [.env.example](../.env.example) as a starting point.
2. Apply the setting with `docker compose up -d listener`. Check that the response mode reads **Observe**.
3. Run `docker compose exec demo python -m selfheal.inject restart`. The demo will stay unhealthy. Look for an `observed` decision.
4. To clear the process-local fault manually, run `docker compose restart demo`. Wait for the alert to clear.
5. To re-enable action, set `HEAL_MODE=active` and run `docker compose up -d listener`. Any still-firing eligible incident may run on a subsequent notification.

Only a demo restart clears the synthetic health fault. A restart preserves the file-based archive and API key faults.

## Interpret a decision

| Result | Meaning and response |
|---|---|
| `requested` | Demo accepted a restart. Confirm a new uptime and restored health. |
| `applied` | Prune or rotation finished. Verify its gauge and the matching resolved alert. |
| `cleared` | The demo found the condition no longer present. No repair was needed. |
| `resolved` | Alertmanager reported recovery. The listener takes no action. |
| `observed` | The receiver is in observe mode. |
| `ignored` or `stale` | The target or alert is outside policy, older than an hour or more than 30 seconds in the future. Check clock synchronization and labels. |
| `duplicate` | The listener already recorded the same action and incident start. Check for a prior request or an interrupted attempt. |
| `cooldown` | A different incident attempted the same action in the last minute. Continued firing can trigger another notification. |
| `error` or `retry` | Dispatch failed or a retry was too soon. The listener returns HTTP 503 to ask Alertmanager to retry. Check the demo, keys and network. |

A pending SQLite reservation survives a listener crash. The same incident stays suppressed while eligible. Inspect the target before any manual repair. Decision counters reset on listener restart. The ledger and stored telemetry persist.

## Trace a problem

In Grafana Explore, select **Prometheus** for these queries.

| Query | Question |
|---|---|
| `up == 0` | Which target cannot be scraped? |
| `demo_healthy == 0` | Is the demo responding but degraded? |
| `ALERTS{alertstate="firing"}` | Which alerts are currently firing? |
| `changes(demo_process_start_time_seconds[5m])` | Did the process start again in the last five minutes? |
| `sum by (action, result) (selfheal_decisions_total)` | What has this listener instance done? |

Select **Loki** to trace recent decisions and the corresponding service events.

```logql
{job="listener"} | json | event="decision"
```

```logql
{job="demo"} | json | event=~"ready|key_rotated|pruned|restart_requested"
```

For an empty timeline check `docker compose logs --tail=60 alloy loki`. For an alert without a decision check `docker compose logs --tail=60 prometheus alertmanager listener`. Inspect the demo using `docker compose logs --tail=60 demo`. Avoid sharing credentials or unreviewed logs.

## Recovery boundaries

- Only `DemoUnhealthy`, `DemoArchivePressure` and `DemoKeyExpiring` with `scope=lab`, `job=demo` and `instance=demo:8080` can trigger repairs.
- Pruning acts only on regular files named `access-YYYYMMDD-NN.log` under `/data/archive` and older than 24 hours. Matching is numeric. The 1 MiB threshold counts eligible files. A larger backlog may require manual review after one batch.
- The key used by the internal demo `/private` endpoint is separate from the two control keys. Rotation immediately invalidates the previous demo key. No client receives it through the alert response.
- The operator-only alerts remain visible in Prometheus and Grafana. Configure an external receiver in [alertmanager.yml](../config/alertmanager.yml) before depending on them to page a human.
- Prometheus uses a seven-day time limit and a 1 GB size target. Loki retention is seven days with asynchronous compaction. Monitor actual disk use and free space. Neither retention policy is a host disk quota.

## Repeat the CI test

Use a fresh disposable project. The test requires Docker, Python 3.11 or newer, active mode, the initial Grafana password and no previous incidents. This example uses a POSIX shell.

```sh
export COMPOSE_PROJECT_NAME=selfheal-check GRAFANA_PORT=3301 CONSOLE_PORT=8788 HEAL_MODE=active
docker compose up -d --build
docker compose run --rm --no-deps --entrypoint /bin/promtool \
  -v "$PWD/tests/rules.test.yml:/tests/rules.test.yml:ro" prometheus test rules /tests/rules.test.yml
python3 -u tests/smoke.py
docker compose down
unset COMPOSE_PROJECT_NAME GRAFANA_PORT CONSOLE_PORT HEAL_MODE
```

The test compares the Docker restart count before and after the drill. It also requires applied and resolved decisions, new key age, empty eligible archives, Grafana data sources and a Loki decision record.

## Reset a disposable lab

`docker compose down` preserves volumes. **Adding `--volumes` permanently removes the selected project's data**, including the audit ledger, telemetry, lab key and Grafana database. Verify the project name with `docker compose ls` first.

To remove only the disposable test project above, use `docker compose -p selfheal-check down --volumes`. Leave the volumes in place for any stack you want to keep.
