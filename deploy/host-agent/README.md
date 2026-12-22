# KSO host agent

Runs on a KSO node's host and bridges the container to the real machine.
Without it KSO is read-only: no host hardware data, no firewall/process/storage actions.

## Components

| File | Runs as | Purpose |
|------|---------|---------|
| `kso_host_agent.py` | cron, every minute | Collects host data (CPU, GPU, disks, network, power, processes, firewall view) and writes `host_monitor_data.json` into the KSO data dir. Collect-only: it never executes queued commands. |
| `queue_worker.py` | systemd (`kso-queue-worker.service`) | Processes signed commands from `host_commands/pending/` every 2 seconds: verifies HMAC + whitelist, executes the handler, writes the result to `host_commands/completed/`. Must be the only queue consumer. |
| `kso-queue-worker.service` | systemd | Unit for the worker. |

`kso_host_agent.py` imports `host_monitor.py` as a library. That file is not vendored here:
copy `scripts/host_monitor.py` from the archie-platform repository next to these scripts.

## Install

```bash
mkdir -p /opt/archie-products/kso/host-monitor /opt/archie-products/kso/secrets
cp kso_host_agent.py queue_worker.py host_monitor.py kso-queue-worker.service \
   /opt/archie-products/kso/host-monitor/
cp kso-queue-worker.service /etc/systemd/system/
chmod 600 /opt/archie-products/kso/secrets/host_command_key 2>/dev/null || true
systemctl daemon-reload && systemctl enable --now kso-queue-worker
```

Cron entry for the collector:

```
* * * * * flock -n /tmp/kso-host-monitor.lock python3 /opt/archie-products/kso/host-monitor/kso_host_agent.py >> /opt/archie-products/kso/host-monitor/run.log 2>&1
```

## Shared secret

`/opt/archie-products/kso/secrets/host_command_key` must contain the same value as
`HOST_COMMAND_HMAC_KEY` in the KSO container (a long random hex string, e.g.
`openssl rand -hex 32`). Only signed commands execute, so keep it out of git.

## Notes

- The collector takes about a minute on a busy host; the cron entry uses `flock`
  so runs never overlap.
- Deployed file names vary by host (e.g. daystrom uses `daystrom_host_monitor.py`
  for `kso_host_agent.py`); the code is identical.
