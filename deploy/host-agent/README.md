# KSO host agent

Runs on a KSO node's host and bridges the container to the real machine.
Without it KSO is read-only: no host hardware data, no firewall/process/storage actions.

## Components

| File | Runs as | Purpose |
|------|---------|---------|
| `kso_host_agent.py` | cron, every minute | Collects host data (CPU, GPU, disks, network, power, processes, firewall view) and writes `host_monitor_data.json` into the KSO data dir. Collect-only: it never executes queued commands. |
| `queue_worker.py` | systemd (`kso-queue-worker.service`) | Processes signed commands from `host_commands/pending/` every 2 seconds: verifies HMAC + whitelist, executes the handler, writes the result to `host_commands/completed/`. Must be the only queue consumer. |
| `kso-queue-worker.service` | systemd | Unit for the worker. |
| `host_monitor.py` | library | The collector/queue engine, vendored here from the platform (`scripts/host_monitor.py`). |
| `hardware_inventory.py` | library | Hardware inventory helpers used by `host_monitor.py`. |
| `install.sh` | root, one shot | Idempotent installer for everything below. |

## Install

```bash
sudo ./install.sh                 # files + systemd worker + cron collector
sudo ./install.sh --no-cron       # skip the collector cron entry
sudo CRON_USER=kytran ./install.sh  # collector cron under an unprivileged user
```

What it does:

1. Copies the four Python files to `/opt/archie-products/kso/host-monitor/`.
2. Creates `/opt/archie-products/kso/secrets/host_command_key` (`openssl rand -hex 32`,
   mode 600) on first install - **set the same value as `HOST_COMMAND_HMAC_KEY`
   in the KSO container** and restart KSO - and never overwrites it later.
3. Installs and enables `kso-queue-worker.service`.
4. Adds the per-minute collector cron entry (idempotent, `flock`-guarded).
5. Prints the sudoers grants for the collector user (see below).

Manual equivalent of the cron entry:

```
* * * * * flock -n /tmp/kso-host-monitor.lock python3 /opt/archie-products/kso/host-monitor/kso_host_agent.py >> /opt/archie-products/kso/host-monitor/run.log 2>&1
```

## Sudoers prerequisites

The **queue worker runs as root** (systemd), so it needs no sudoers grants -
the HMAC signature and the handler whitelist are the control there.

The **collector runs unprivileged** (cron user) and uses `sudo -n` for read-only
probes. Without grants it still runs; the privileged fields are just empty.
Add what you want it to see to `/etc/sudoers.d/kso-host-agent` (verify paths
with `command -v` first - they differ per distro):

```
# DMI tables: memory, CPU, cache, baseboard, system, BIOS, PCI slots
kytran ALL=(root) NOPASSWD: /usr/sbin/dmidecode
# Disk health (SMART)
kytran ALL=(root) NOPASSWD: /usr/sbin/smartctl
# Listening/established sockets with owning process
kytran ALL=(root) NOPASSWD: /usr/bin/ss
# LVM inventory
kytran ALL=(root) NOPASSWD: /usr/sbin/pvs, /usr/sbin/vgs, /usr/sbin/lvs
```

Replace `kytran` with the collector cron user. Privileged queue actions
(firewall changes, service control, storage mutations) execute through the
root worker, so no additional grants are needed for them.

## Shared secret

`/opt/archie-products/kso/secrets/host_command_key` must contain the same value as
`HOST_COMMAND_HMAC_KEY` in the KSO container (a long random hex string, e.g.
`openssl rand -hex 32`). Only signed commands execute, so keep it out of git.

## Notes

- The collector takes about a minute on a busy host; the cron entry uses `flock`
  so runs never overlap.
- Deployed file names vary by host (e.g. daystrom uses `daystrom_host_monitor.py`
  for `kso_host_agent.py`); the code is identical.
- `host_monitor.py` is vendored from the ARCHIE platform repo
  (`scripts/host_monitor.py`); update it by copying the newer platform version
  over and re-running `install.sh`.
