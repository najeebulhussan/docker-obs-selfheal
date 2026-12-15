# Bring your own services

Run these commands in a fresh project directory with Python 3.11+ and Docker Compose. The first command previews the inventory without changing any files.

~~~sh
python3 -m selfheal.onboard examples/services.toml --plan
python3 -m selfheal.onboard examples/services.toml -o compose.services.json
docker compose -f compose.yaml -f examples/apps.yaml -f compose.services.json up -d --build
docker compose exec listener python -m selfheal.fleet plan
~~~

The extra services are plain Python HTTP applications. Neither service needs access to the monitoring network. The listener checks each app over its own Unix socket in a named volume. Only catalog is armed. Reports is observe-only.

~~~sh
docker compose -f compose.yaml -f examples/apps.yaml -f compose.services.json exec catalog touch /tmp/shop-fault
docker compose -f compose.yaml -f examples/apps.yaml -f compose.services.json exec reports touch /tmp/shop-fault
docker compose exec listener python -m selfheal.fleet plan
docker compose exec listener python -m selfheal.fleet history --json
~~~

Watch catalog recover after a sustained failure. Reports stays degraded until you clear its fault manually.

~~~sh
docker compose -f compose.yaml -f examples/apps.yaml -f compose.services.json exec reports rm -f /tmp/shop-fault
docker compose -f compose.yaml -f examples/apps.yaml -f compose.services.json down
~~~
