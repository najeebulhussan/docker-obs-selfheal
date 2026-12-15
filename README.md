# docker-obs-selfheal

Start a local incident-response lab with Prometheus, Alertmanager, Grafana, Loki and Alloy.
Exercise three Python runbooks without sharing the Docker socket.

~~~sh
docker compose up -d --build
docker compose exec grafana cat /run/grafana/key
~~~

Sign in to [Grafana](http://127.0.0.1:3000) as **admin** with the generated password.
Once the dashboard shows **Healthy**, run the following drill.

~~~sh
docker compose exec demo python -m selfheal.inject all
docker compose logs -f listener demo
~~~

This intentionally degrades the bundled service, creates synthetic archives and ages a lab key.
The service checks each fault again before repairing it. Only the demo is eligible.
Use HEAL_MODE=observe in a local .env to record decisions without triggering actions.

[MIT License](LICENSE)
