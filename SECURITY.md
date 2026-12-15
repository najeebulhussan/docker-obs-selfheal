# Security and deployment boundaries

This project is a single-host lab with a deliberately faultable workload. Run it on a trusted Docker installation. Do not attach untrusted containers or expose the backend to the internet.

## What has authority

| Principal | Access |
|---|---|
| Bootstrap | One-shot root process without networking. Initializes named volumes and random secrets, then exits. |
| Alertmanager | Read-only webhook key. Can submit alerts to the listener. |
| Listener | Operator, webhook and demo control keys. Can reach three fixed demo operations and contact each explicitly mounted guard. Persists decisions and verification state. |
| Optional guard | Can stop its own foreground process group. Checks only a preconfigured loopback path. Each service has its own socket volume. |
| Demo | Control key, private API key, synthetic archives and its own event files. Can exit its own process. |
| Alloy | Reads the two event directories and writes its tail positions. |
| Grafana | Reads its initial password and connects to metrics and logs. Its admin account is privileged within Grafana. |
| Docker operator | Full control over the lab and access to its secrets. Protect access to the daemon and volumes. |

The operator key, control key, incoming webhook key and Grafana password are independent random values. Only the relevant volumes are mounted into each service. The bootstrap process preserves keys on subsequent starts. Named volumes are not encrypted by this project.

## Limits of the design

- Traffic inside the backend network is plaintext. Bearer keys authenticate possession, without sender attestation. A compromised backend peer could reach unauthenticated monitoring APIs. Keep those APIs private.
- The internal HTTP handlers have limited concurrency and request timeouts. They are designed for small trusted deployments. Use TLS, workload identities, rate limits and a maintained ingress stack for communications across trust boundaries.
- A service label must match the inventory exactly. Alert text cannot introduce commands, paths, ports or new destinations. The guard independently checks the boot ID and local health before stopping its process group.
- No container mounts the Docker socket. The demo can respond to a restart request only while its control endpoint is responsive. A hang or network outage needs a separate operator or an orchestrator health policy.
- The deduplication ledger assumes a single listener and a reliable local clock. A crash after reservation can leave a pending attempt. Inspect the workload before intervening. Exactly-once delivery is not guaranteed.
- A single local key replacement is sufficient for the demo. A real rotation needs a secret manager, client rollout, verification and a rollback or overlap window. The drill never changes the webhook or Grafana credentials.
- Local audit files and Loki data are mutable by the host administrator. Use an independent audit sink for compliance requirements. Image versions are tags. Review and pin verified digests before relying on them in production.

## Operator console

The console listens separately from the webhook. The console key authorizes both reads and decisions, including approving disruptive restarts of manually enrolled services. Keep it in a private terminal. The browser uses an in-memory bearer key and same-origin requests. Reload or lock the console to clear the browser state. Hosts and origins are checked in addition to the key. There is no multi-user identity system, SSO or independent sign-off. Manual approval is enforced by the listener. Active and manual service guards both accept eligible restart requests from that listener.

The local port mapping and a dedicated bridge restrict host exposure. A Docker administrator can access keys and change these controls. Use a trusted machine and avoid sharing a daemon with other tenants. This is plain HTTP. Do not expose the port as a remote admin interface. Downloaded reports can contain internal service names and incident times.

## Optional service enrollment

The inventory and the generated overlay are trusted deployment inputs. Review the executable, arguments, health endpoint, mount paths and restart policy before deploying. Keep credentials out of command lines, generated files and version control. Each enrollment replaces the service entrypoint and command. Recreating an existing container interrupts its workload, even when the guard is configured to observe.

The volume boundary controls access to the Unix socket. Only the workload and the listener need the runtime mount. The short-lived bootstrap process prepares the directory on startup. Never share these volumes with other containers. A read-only mount still allows the listener to communicate with the socket. An observe-mode guard rejects restart commands itself.

Assume code inside the workload can manipulate its own health, guard socket or process. A compromised listener can contact all enrolled guards. The local checks constrain accidental restarts but do not establish remote attestation. The guard does not accept a program name or arbitrary arguments over the socket.

## Extending a runbook

Use a separate service identity for each workload. Define one fixed action with an explicit precondition, bounded changes, idempotent behavior and an independent recovery signal. Start in observe mode. Exercise retries, unexpected targets, rollback and loss of contact in staging. Route persistent failures to a staffed on-call channel before enabling automation.

## Reporting security issues

For a suspected security issue, use GitHub private vulnerability reporting if enabled or contact the maintainer privately. Do not post working secrets, raw environment dumps or private infrastructure details in a public issue.
