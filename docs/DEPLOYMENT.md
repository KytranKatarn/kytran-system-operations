# Deployment reference

How a KSO node is put together and what every knob does. The README covers the
quick start; this file covers a real deployment: secrets, the host agent, the
command queue, and a multi-node fleet.

## Architecture

```
KSO container (web UI + API)                 Host agent (root-capable)
─────────────────────────────               ──────────────────────────
kytran-system-operations   ── /data ──►     host-monitor/kso_host_agent.py  (cron, 1/min)
  ├─ SQLite  data.db                        host-monitor/queue_worker.py    (systemd, 2s loop)
  ├─ host_monitor_data.json  ◄────────────  collects CPU/GPU/disk/net/power
  └─ host_commands/          ── signed ──►  validates HMAC + whitelist, executes
                                            writes result back to host_commands/completed/
```

The container never runs privileged commands itself. Actions (firewall,
process kill, container restart, storage) are written as signed JSON files and
executed by the host agent, which is the only component with root access.

## Environment variables

### Core

| Variable | Default | Description |
|----------|---------|-------------|
| `KSO_PORT` | `8085` | Server port inside the container |
| `KSO_BIND` | `127.0.0.1` | Host bind address for the published port |
| `KSO_THEME` | `kytran` | `kytran`, `lcars`, `midnight`, `arctic`, `ember` |
| `ARCHIE_BASE_DIR` | `/data` | Shared data dir (host data + command queue) |
| `GIT_SHA`, `BUILD_TIME` | `unknown` | Stamped into the image tag |
| `DOCKER_GID` | `988` | Host docker group id |

### Database (PostgreSQL sidecar)

| Variable | Default | Description |
|----------|---------|-------------|
| `DB_HOST` | `postgres` | Sidecar host |
| `DB_PORT` | `5432` | |
| `DB_NAME` | `sysops` | |
| `DB_USER` | `sysops` | |
| `DB_PASSWORD_FILE` | `/run/secrets/db_password` | Docker secret with the password |

### Auth / SSO (Kytran Account Center)

| Variable | Description |
|----------|-------------|
| `KYTRAN_CLIENT_ID` | OIDC client id for this node |
| `KYTRAN_CLIENT_SECRET` | OIDC client secret |
| `KYTRAN_AUTH_URL` | Account Center base URL |
| `KYTRAN_REDIRECT_URI` | e.g. `https://daystrom.kytranempowerment.com/auth/kytran/callback` |
| `KSO_ARCHIE_HUB_URL` | Hub URL for SSO + entitlements |

SSO is enabled only when the hub URL and client secret are both configured.
The redirect URI must be registered for that client in the Account Center.
Local admin login keeps working regardless.

### Host command queue

| Variable | Description |
|----------|-------------|
| `HOST_COMMAND_HMAC_KEY` | Shared secret signing queued commands (must match the agent) |

### Fleet / service token

| Variable | Description |
|----------|-------------|
| `FLEET_NODE_HOSTS` | Comma-separated mesh hosts shown in the fleet views |
| `KSO_SERVICE_TOKEN` | Shared token allowing mesh peers (e.g. the platform Operations Center) to read the API without a browser session (`X-KSO-Service-Token` header) |

### Power / PSU (optional, for accurate watt accounting)

`PSU1_WATTS`, `PSU2_WATTS`, `PSU1_MODEL`, `PSU2_MODEL`, `PSU_12V_AMPS`,
`PSU_AUX_6PIN`, `PSU_SLOT_WATTS_EACH`.

## Secrets

Keep real values out of git:

- DB password: docker secret (`secrets/db_password.txt` → `/run/secrets/db_password`).
- `HOST_COMMAND_HMAC_KEY`, `KSO_SERVICE_TOKEN`, OIDC client secret: `.env`
  (git-ignored) or a `docker-compose.override.yml` (git-ignored).
- Rotate anything that has ever lived in a plain container environment.

## Host agent setup

1. Install `host_monitor.py`, `hardware_inventory.py` and the agent wrapper in
   `/opt/archie-products/kso/host-monitor/`.
2. Generate a shared secret and expose it to both sides:

   ```bash
   openssl rand -hex 32 > /opt/archie-products/kso/secrets/host_command_key
   chmod 600 /opt/archie-products/kso/secrets/host_command_key
   ```

3. Run the collector every minute:

   ```
   * * * * * flock -n /tmp/kso-host-monitor.lock python3 /opt/archie-products/kso/host-monitor/kso_host_agent.py >> /opt/archie-products/kso/host-monitor/run.log 2>&1
   ```

4. Run the queue worker as a service (it must be the only queue consumer, or
   two processes could execute the same command):

   ```ini
   [Unit]
   Description=KSO host command queue worker
   After=network.target

   [Service]
   ExecStart=/usr/bin/python3 /opt/archie-products/kso/host-monitor/queue_worker.py
   Restart=always
   RestartSec=3

   [Install]
   WantedBy=multi-user.target
   ```

   ```bash
   systemctl daemon-reload && systemctl enable --now kso-queue-worker
   ```

5. Grant the agent user `sudo` for the operations you want to allow (UFW,
   systemctl, docker, smartctl, dmidecode…). The command whitelist and HMAC
   signature are enforced on top of that.

## Enabling UFW safely

Before `ufw enable`, allow every path you need, then enable:

```bash
ufw default deny incoming
ufw default allow outgoing
ufw allow 22/tcp                 # SSH
ufw allow in on tailscale0       # whole tailnet
ufw allow from 192.168.1.0/24    # LAN
ufw allow from 172.16.0.0/12     # docker networks (container -> host)
ufw enable
```

Docker-published ports bypass UFW through Docker's own iptables chain; bind
them to a LAN/Tailscale address if you need them restricted.

## Multi-node fleet

Each node runs its own KSO. The platform Operations Center
(`/tools/system-operations/center`) lists active nodes from `remote_nodes` and
reads each node's `/dashboard/api/overview` with `X-KSO-Service-Token`. KSO is
expected on port `8085` of each node's mesh IP.

## Upgrading

```bash
git -C /opt/archie-products/kso pull
cd /opt/archie-products/kso
docker compose build kytran-system-operations
docker compose up -d kytran-system-operations
```

Keep the deployment source in a checkout and the runtime config
(`.env`, `docker-compose.override.yml`, `secrets/`, `data/`) untracked.

## Verification

```bash
curl -s http://127.0.0.1:8085/health
# {"healthy":true,"service":"kytran-system-operations"}
```

Queue round trip (inside the container):

```bash
python3 -c "from kytran_system_operations.services.host_command_client import submit_and_wait; print(submit_and_wait('firewall_status', {}, timeout=25))"
```
