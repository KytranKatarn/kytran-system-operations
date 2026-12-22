#!/bin/bash
# KSO host agent installer.
#
# Idempotent: safe to re-run after an upgrade. Installs the collector wrapper,
# the queue worker, its systemd unit and the (vendored) host_monitor library,
# then enables the worker and the per-minute collector cron entry.
#
# Usage (as root):
#   ./install.sh                     # install + enable everything
#   ./install.sh --no-cron           # skip the collector cron entry
#   CRON_USER=kytran ./install.sh    # collector cron for an unprivileged user
#
# The sudoers grants the unprivileged collector needs are PRINTED, never
# installed: review them and add them to /etc/sudoers.d yourself.
set -euo pipefail

KSO_HOME="${KSO_HOME:-/opt/archie-products/kso}"
HOST_MONITOR_DIR="$KSO_HOME/host-monitor"
SECRETS_DIR="$KSO_HOME/secrets"
KEY_FILE="$SECRETS_DIR/host_command_key"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALL_CRON=1
CRON_USER="${CRON_USER:-${SUDO_USER:-root}}"

while [ $# -gt 0 ]; do
    case "$1" in
        --no-cron) INSTALL_CRON=0 ;;
        --cron-user) CRON_USER="$2"; shift ;;
        -h|--help) sed -n '2,14p' "$0"; exit 0 ;;
        *) echo "unknown option: $1" >&2; exit 2 ;;
    esac
    shift
done

if [ "$(id -u)" -ne 0 ]; then
    echo "install.sh must run as root (sudo ./install.sh)" >&2
    exit 1
fi

echo "==> Installing KSO host agent into $HOST_MONITOR_DIR"
install -d -m 755 "$HOST_MONITOR_DIR" "$SECRETS_DIR"

for f in kso_host_agent.py queue_worker.py host_monitor.py hardware_inventory.py; do
    if [ ! -f "$HERE/$f" ]; then
        echo "missing $f next to install.sh" >&2
        exit 1
    fi
    install -m 644 "$HERE/$f" "$HOST_MONITOR_DIR/$f"
done

# Shared HMAC secret: generate on first install, never overwrite, always 600.
if [ ! -s "$KEY_FILE" ]; then
    umask 077
    openssl rand -hex 32 > "$KEY_FILE"
    echo "==> Generated $KEY_FILE"
    echo "    IMPORTANT: set the same value as HOST_COMMAND_HMAC_KEY in the KSO"
    echo "    container environment (docker-compose override) and restart KSO."
else
    chmod 600 "$KEY_FILE"
    echo "==> Existing $KEY_FILE kept (chmod 600)"
fi

echo "==> Installing systemd unit kso-queue-worker"
install -m 644 "$HERE/kso-queue-worker.service" /etc/systemd/system/kso-queue-worker.service
systemctl daemon-reload
systemctl enable --now kso-queue-worker
systemctl --no-pager --lines=0 status kso-queue-worker || true

if [ "$INSTALL_CRON" -eq 1 ]; then
    CRON_LINE="* * * * * flock -n /tmp/kso-host-monitor.lock python3 $HOST_MONITOR_DIR/kso_host_agent.py >> $HOST_MONITOR_DIR/run.log 2>&1"
    echo "==> Ensuring collector cron entry for user: $CRON_USER"
    EXISTING="$(crontab -u "$CRON_USER" -l 2>/dev/null || true)"
    if printf '%s\n' "$EXISTING" | grep -qF "kso_host_agent.py"; then
        echo "    already present"
    else
        { printf '%s\n' "$EXISTING"; printf '%s\n' "$CRON_LINE"; } | sed '/^$/d' | crontab -u "$CRON_USER" -
        echo "    added"
    fi
fi

echo
echo "==> Done. Sudoers prerequisites for the unprivileged collector user"
echo "    ($CRON_USER) - review and add to /etc/sudoers.d/kso-host-agent:"
echo
cat <<EOF
    # read-only probes used by the collector; substitute real paths from \`command -v\`
    $CRON_USER ALL=(root) NOPASSWD: /usr/sbin/dmidecode, /usr/sbin/smartctl, /usr/bin/ss, /usr/sbin/pvs, /usr/sbin/vgs, /usr/sbin/lvs
EOF
echo
echo "    The queue worker runs as root via systemd and needs no sudoers grants."
echo "    Without these grants the collector still runs - privileged fields are empty."
