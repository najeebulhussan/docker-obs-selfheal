# Bring your own services

Run these commands in a fresh project directory with Python 3.11+ and Docker Compose. The first command previews the inventory without changing any files.

~~~sh
python3 -m selfheal.onboard examples/services.toml --plan
python3 -m selfheal.onboard examples/services.toml -o compose.services.json
docker compose -f compose.yaml -f examples/apps.yaml -f compose.services.json up -d --build
docker compose exec listener python -m selfheal.fleet plan
~~~

The extra services are plain Python HTTP applications. None of these services need access to the monitoring network. The listener checks each app over its own Unix socket in a named volume. Catalog is automatic. Billing requires approval. Reports is observe-only. Get the key with `docker compose exec listener cat /run/operator/key` and open [the console](http://127.0.0.1:8787).

~~~sh
docker compose -f compose.yaml -f examples/apps.yaml -f compose.services.json exec catalog touch /tmp/shop-fault
docker compose -f compose.yaml -f examples/apps.yaml -f compose.services.json exec billing touch /tmp/shop-fault
docker compose -f compose.yaml -f examples/apps.yaml -f compose.services.json exec reports touch /tmp/shop-fault
docker compose exec listener python -m selfheal.fleet plan
docker compose exec listener python -m selfheal.fleet history --json
~~~

Watch catalog recover automatically. After a sustained failure select **Review** in the billing approval queue and **Approve restart**. Check for **Verified** in the [console](console.md). Denial leaves the app degraded. Repeated notifications for the same incident cannot trigger a second approval. Reports stays degraded until you clear the fault manually. Run the following commands to remove synthetic faults and stop the example.

~~~sh
docker compose -f compose.yaml -f examples/apps.yaml -f compose.services.json exec billing rm -f /tmp/shop-fault
docker compose -f compose.yaml -f examples/apps.yaml -f compose.services.json exec reports rm -f /tmp/shop-fault
docker compose -f compose.yaml -f examples/apps.yaml -f compose.services.json down
~~~

## Onboard an existing application

Use a disposable staging copy first. The generated override replaces the container entrypoint, command and restart policy. Applying it recreates the selected containers. Observe mode disables automated responses and still installs the supervisor.

1. Place an application Compose file such as `apps.local.yaml` next to the repository's `compose.yaml`. Check that build paths and bind mounts resolve from the repository root. Keep private app definitions out of Git. The generator does not need access to your Docker daemon.
2. Choose a single-replica Linux service that has Python 3.11+ available as `python3`. It must run one foreground command, support graceful SIGTERM and expose a local HTTP health endpoint. The application itself may be written in another language. Avoid stateful services without a tested restart procedure.
3. Create `services.local.toml`. Replace the example command with the complete startup argument list, including any required original entrypoint. The service name must match the app Compose file. The endpoint must be safe for repeated GET requests.

~~~toml
[services.orders]
mode = "observe"
port = 8000
path = "/healthz"
command = ["python3", "-m", "orders"]
~~~

4. Preview and render the configuration. The output file is created exclusively. Use a new filename for revisions. The preview prints service, mode, port and path. It never starts workloads.

~~~sh
python3 -m selfheal.onboard services.local.toml --plan
python3 -m selfheal.onboard services.local.toml -o compose.services.json
docker compose -f compose.yaml -f apps.local.yaml -f compose.services.json config --quiet
docker compose -f compose.yaml -f apps.local.yaml -f compose.services.json up -d --build
~~~

5. Check the live plan with `docker compose exec listener python -m selfheal.fleet plan --json`. Open **Service recovery** from the main Grafana dashboard. Confirm health during normal traffic and during a controlled staging failure. The base stack and overlay must always use the same Compose project name.
6. To require operator approval set `mode = "manual"`. For automatic restarts set `mode = "active"`. After either change, generate a new override file and rerun the same Compose commands with that filename. Use the same three files for subsequent lifecycle commands. Global `HEAL_MODE=observe` overrides all per-service active settings. Changing only the global setting and recreating the listener is a way to suspend automation without recreating the application.
7. To remove the supervisor, bring up the original application definition without the generated override. Use the same project name and verify the original command, restart policy and health after recreation. Keep the SQLite volumes if you need incident history.

## Decision and verification rules

| Condition | What happens |
|---|---|
| HTTP 2xx | Healthy. The guard rejects a restart request. |
| HTTP 5xx | The listener samples every three seconds. Prometheus and the listener independently require 20 seconds of failure. |
| Timeout, unavailable socket, redirect, 4xx or other response | Unknown. No restart. An operator alert fires after 45 seconds of unknown health. |
| Eligible and manual | The console queues one approval bound to the failure and process. It expires in ten minutes. |
| Eligible and active | The listener reserves an attempt in SQLite. The guard checks the process identity and health again, then terminates only its own app. Docker starts the container again. |
| Response lost | The listener waits for evidence of recovery. It does not replay the same request. |
| New boot and two healthy probes | The attempt becomes verified. Elapsed time measures reservation to verification and excludes alert detection. |
| No verification within 75 seconds | The attempt times out. The unverified alert remains until a new attempt replaces that outcome. Inspect the application manually. |
| Duplicate or older incident | Suppressed. A new failure period requires a fresh alert start time. |
| Repeated failure | A 90-second cooldown and two reservations per rolling 15 minutes apply independently per service. A cleared or uncertain request also consumes a reservation. |

The budget limits **listener requests**. Docker can independently restart a crashing application under `unless-stopped`. Use a separate crash-loop policy if that behavior is unsuitable. Health checks must reflect a local fault that a restart can fix. An upstream outage reported as a 5xx can cause unnecessary restarts.

The CLI shows up to 50 recent reservations from the last seven days for currently enrolled services. SQLite survives listener restarts. To review observation decisions and suppressed requests, use the Loki timeline. The following LogQL query narrows it to the example service.

~~~logql
{job="listener"} | json | service="catalog"
~~~

## Compatibility

The overlay accepts up to 12 services. Use lowercase names beginning with a letter and containing up to 39 letters, digits and hyphens. Stack service names are reserved. Use Linux named volumes supporting Unix sockets. Keep `/opt/selfheal-guard.py` and `/run/selfheal` free in the app image and avoid multiple replicas sharing the same socket volume. Keep independent copies of the stack under different Compose project names.

On Windows, use Docker Desktop with Linux containers and `py -3.13` in place of host-side `python3` if that is your installed interpreter. The commands inside containers stay unchanged.
