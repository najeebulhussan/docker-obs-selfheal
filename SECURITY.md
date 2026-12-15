# Security and deployment boundaries

This project is a single-host lab with a deliberately faultable workload. Run it on a trusted Docker installation. Do not attach untrusted containers or expose the backend to the internet.

## What has authority

| Principal | Access |
|---|---|
| Bootstrap | One-shot root process without networking. Initializes named volumes and random secrets, then exits. |
| Alertmanager | Read-only webhook key. Can submit alerts to the listener. |
| Listener | Webhook and demo control keys. Can reach three fixed operations on the demo. Writes only its ledger and event files. |
| Demo | Control key, private API key, synthetic archives and its own event files. Can exit its own process. |
| Alloy | Reads the two event directories and writes its tail positions. |
| Grafana | Reads its initial password and connects to metrics and logs. Its admin account is privileged within Grafana. |
| Docker operator | Full control over the lab and access to its secrets. Protect access to the daemon and volumes. |

The control key, incoming webhook key and Grafana password are independent random values. Only the relevant volumes are mounted into each service. The bootstrap process preserves keys on subsequent starts. Named volumes are not encrypted by this project.

## Limits of the design

- Traffic inside the backend network is plaintext. Bearer keys authenticate possession, without sender attestation. A compromised backend peer could reach unauthenticated monitoring APIs. Keep those APIs private.
- The internal HTTP handlers have limited concurrency and request timeouts. They are designed for small trusted deployments. Use TLS, workload identities, rate limits and a maintained ingress stack for communications across trust boundaries.
- Alert labels cannot select a shell command, host path, arbitrary URL, container name or secret. The target service independently checks whether a repair is still necessary.
- No container mounts the Docker socket. The demo can respond to a restart request only while its control endpoint is responsive. A hang or network outage needs a separate operator or an orchestrator health policy.
- The deduplication ledger assumes a single listener and a reliable local clock. A crash after reservation can leave a pending attempt. Inspect the workload before intervening. Exactly-once delivery is not guaranteed.
- A single local key replacement is sufficient for the demo. A real rotation needs a secret manager, client rollout, verification and a rollback or overlap window. The drill never changes the webhook or Grafana credentials.
- Local audit files and Loki data are mutable by the host administrator. Use an independent audit sink for compliance requirements. Image versions are tags. Review and pin verified digests before relying on them in production.

## Extending a runbook

Use a separate service identity for each workload. Define one fixed action with an explicit precondition, bounded changes, idempotent behavior and an independent recovery signal. Start in observe mode. Exercise retries, unexpected targets, rollback and loss of contact in staging. Route persistent failures to a staffed on-call channel before enabling automation.

## Reporting security issues

For a suspected security issue, use GitHub private vulnerability reporting if enabled or contact the maintainer privately. Do not post working secrets, raw environment dumps or private infrastructure details in a public issue.
