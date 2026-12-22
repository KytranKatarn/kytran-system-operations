#!/usr/bin/env python3
"""KSO host command queue worker.

Runs continuously (systemd: kso-queue-worker) and processes signed commands
from KSO every couple of seconds, so UI actions get a result well inside the
30 s the web client waits. Data collection stays on the once-a-minute cron.

The wrapper (kso_host_agent / daystrom_host_monitor) must NOT process the
queue as well, or two processes could execute the same command.
"""

import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

_KEY_FILE = "/opt/archie-products/kso/secrets/host_command_key"
try:
    _key = open(_KEY_FILE).read().strip()
    if _key:
        os.environ.setdefault("HOST_COMMAND_HMAC_KEY", _key)
except OSError:
    pass

import host_monitor as h  # noqa: E402

DATA_DIR = os.environ.get("KSO_DATA_DIR", "/opt/archie-products/kso/data/app")
h.COMMANDS_DIR = os.path.join(DATA_DIR, "host_commands")
h.PENDING_DIR = os.path.join(h.COMMANDS_DIR, "pending")
h.COMPLETED_DIR = os.path.join(h.COMMANDS_DIR, "completed")
h.COMMAND_LOG_FILE = os.path.join(h.COMMANDS_DIR, "command_log.jsonl")


def main():
    h.ensure_command_dirs()
    print("queue worker up, watching", h.PENDING_DIR, flush=True)
    while True:
        try:
            h.process_command_queue()
        except Exception as exc:  # noqa: BLE001
            print("queue error: %s" % str(exc)[:200], flush=True)
        time.sleep(2)


if __name__ == "__main__":
    main()
