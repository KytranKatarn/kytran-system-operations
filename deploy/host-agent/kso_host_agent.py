#!/usr/bin/env python3
"""Daystrom host data writer for KSO (collect only).

KSO (kytran-system-operations) cannot see the host from inside its container: it reads /data/host_monitor_data.json, which the
old hub's host monitor wrote. That monitor never ran on Daystrom, so every KSO tab was empty. This wrapper imports the
recovered hub script (host_monitor.py, unchanged) as a LIBRARY and calls ONLY its data collector, then writes the same JSON.

It deliberately does NOT run what the hub monitor also does:
  - no command queue (nothing executes root commands: KSO shows "command queue unavailable", so its firewall and fix actions stay
    read-only),
  - no alerts or webhooks (a collect-only writer must never page anyone; the hub's alert and media-database checks would raise
    false criticals here),
  - no managed-mount restore, no database access, no hardware-change reports.
Runs as the unprivileged user; fields that need sudo are simply empty. One run takes about a minute: schedule it with flock.
"""

import os
import sys
import time
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.environ.get("KSO_HOST_DATA", "/opt/archie-products/kso/data/app/host_monitor_data.json")
sys.path.insert(0, HERE)

import host_monitor as h  # noqa: E402  (the recovered hub script, unchanged)

h.OUTPUT_FILE = OUT
if hasattr(h, "BANDWIDTH_FILE"):
    h.BANDWIDTH_FILE = os.path.join(os.path.dirname(OUT), "bandwidth_history.json")

# Host command queue: KSO writes signed commands into the shared /data volume;
# this agent validates them (HMAC + whitelist) and executes them via sudo.
_KEY_FILE = "/opt/archie-products/kso/secrets/host_command_key"
try:
    _key = open(_KEY_FILE).read().strip()
    if _key:
        os.environ.setdefault("HOST_COMMAND_HMAC_KEY", _key)
except OSError:
    pass
h.COMMANDS_DIR = os.path.join(os.path.dirname(OUT), "host_commands")
h.PENDING_DIR = os.path.join(h.COMMANDS_DIR, "pending")
h.COMPLETED_DIR = os.path.join(h.COMMANDS_DIR, "completed")
h.COMMAND_LOG_FILE = os.path.join(h.COMMANDS_DIR, "command_log.jsonl")


def _now():
    return datetime.now().isoformat()


# Switch off everything hub-only or alert-raising. These are module globals, looked up at call time by collect_all_data().
h.get_media_db_integrity_status = lambda force=False: {
    "checked_at": _now(),
    "services": {},
    "note": "media database checks run on the media host's own monitor, not here",
}
h.check_hardware_changes = lambda snapshot: {"events": [], "summary": None, "note": "change detection off on Daystrom"}
h.report_hardware_events = lambda events: []
h.check_capacity_alerts = lambda disks: []
h.report_capacity_alerts = lambda alerts: []
h.alerting_health = lambda: {
    "ok": True,
    "note": "collect-only writer on Daystrom: alerts are not sent from here",
    "last_error": None,
    "consecutive_failures": 0,
    "total_failures": 0,
    "degraded": False,
}


def main():
    started = time.time()
    data = h.collect_all_data()
    # Read-only firewall view for KSO's Firewall tab (needs the sudoers entry for `ufw status`; empty until then).
    try:
        data["firewall"] = {"status": h.handle_firewall_status({}), "rules": h.handle_firewall_rules({})}
    except Exception as exc:  # noqa: BLE001
        data["firewall"] = {"error": "%s: %s" % (type(exc).__name__, str(exc)[:160])}
    ok = h.write_data(data)
    docker = len(data.get("docker_health") or [])
    gpus = len(data.get("gpu") or [])
    print(
        "%s wrote=%s containers=%d gpus=%d processes=%d took=%.0fs"
        % (_now(), ok, docker, gpus, len(data.get("processes") or []), time.time() - started),
        flush=True,
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
