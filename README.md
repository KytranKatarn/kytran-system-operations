<div align="center">

# System Operations Manager

**Self-hosted server management dashboard**

CPU • RAM • Disk • Docker • Network • Firewall — all in one beautiful interface.

[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.9%2B-3776ab.svg)](https://python.org)
[![Docker](https://img.shields.io/badge/Docker-Ready-2496ed.svg)](https://hub.docker.com)

[Features](#features) • [Quick Start](#quick-start) • [Screenshots](#screenshots) • [Themes](#themes) • [Documentation](#documentation)

</div>

---

## Why System Operations Manager?

Most server management tools are either too complex (Webmin), too limited (Cockpit), or focused on just containers (Portainer). System Operations Manager gives you **everything in one place** with a clean, modern interface.

| Feature | Kytran KSO | Portainer | Cockpit | Webmin |
|---------|:---------:|:---------:|:-------:|:------:|
| CPU/RAM/Disk monitoring | ✅ | ❌ | ✅ | ✅ |
| Docker + Compose stacks | ✅ | ✅ | ✅ | ❌ |
| UFW Firewall management | ✅ | ❌ | ❌ | ✅ |
| LVM Storage management | ✅ | ❌ | ✅ | ✅ |
| Network port mapping | ✅ | ❌ | ❌ | ❌ |
| File browser | ✅ | ❌ | ❌ | ✅ |
| Process management | ✅ | ❌ | ✅ | ✅ |
| Health alerts + webhooks | ✅ | ❌ | ❌ | ❌ |
| Config-driven themes | ✅ | ❌ | ❌ | ✅ |
| Single-file install | ✅ | ✅ | ✅ | ❌ |

## Features

### 🖥️ Real-Time Monitoring
CPU, memory, disk usage with auto-refresh gauges. Hardware detection with upgrade recommendations.

### 🐳 Docker Management
Full container lifecycle — start, stop, restart, logs. Multi-stack orchestration with compose editor. Health monitoring for all stacks.

### 🔥 Firewall Management
UFW rules management — add, edit, delete rules. Enable/disable firewall. Visual rule table with port/protocol/action.

### 💾 Storage Management
Disk map with mount points, LVM volume management (extend, resize), RAID status, file browser with directory navigation.

### 🌐 Network Monitoring
Interface status, active connections, port mapping, bandwidth usage. See what's listening on which ports.

### ⚡ Process Control
Real-time process table sorted by CPU/memory. Kill processes directly. Systemd service management — start, stop, restart, enable, disable.

### 🔔 Health Alerts
Configurable alerts for CPU, memory, disk thresholds. Webhook integration for Slack, Discord, custom endpoints.

### 🎨 Themeable
Ships with five themes:
- **Kytran** (default) — Clean, modern, professional blue
- **LCARS** — Sci-fi command center (premium — cyan on black)
- **Midnight** — Purple-accented dark DevOps aesthetic
- **Arctic** — Clean light theme for bright environments
- **Ember** — Warm orange terminal aesthetic

Theme access is tier-gated: Free gets 2, Pro gets 3, Business/Enterprise gets all 5.
Select themes in Settings or set via environment variable. Create custom themes with a simple JSON config file.

## Screenshots

| Dashboard | Docker Stacks |
|-----------|--------------|
| ![Dashboard](docs/screenshots/dashboard.png) | ![Docker](docs/screenshots/docker.png) |

| Storage & LVM | Network |
|---------------|---------|
| ![Storage](docs/screenshots/storage.png) | ![Network](docs/screenshots/network.png) |

| Hardware Info | Processes |
|--------------|-----------|
| ![Hardware](docs/screenshots/hardware.png) | ![Processes](docs/screenshots/processes.png) |

## Quick Start

### pip install

```bash
pip install kytran-system-operations
kytran-system-operations
```

Open http://localhost:8085 and create your admin account.

### Docker

```bash
docker run -d \
  --name kytran-system-operations \
  -p 8085:8085 \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v kso-data:/data \
  ghcr.io/kytrankatarn/kytran-system-operations
```

### Docker Compose

```yaml
version: "3.8"
services:
  kytran-system-operations:
    image: ghcr.io/kytrankatarn/kytran-system-operations
    ports:
      - "8085:8085"
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
      - kso-data:/data
      - /proc:/host/proc:ro
      - /sys:/host/sys:ro
    environment:
      - KSO_SECRET_KEY=your-secret-key
      - KSO_THEME=kytran
    restart: unless-stopped

volumes:
  kso-data:
```

## Configuration

See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for the full deployment reference (secrets, host agent, command queue, multi-node fleet, firewall).

| Environment Variable | Default | Description |
|---------------------|---------|-------------|
| `KSO_SECRET_KEY` | `change-me` | Flask secret key |
| `KSO_PORT` | `8080` | Server port |
| `KSO_HOST` | `0.0.0.0` | Bind address |
| `KSO_THEME` | `kytran` | Theme name (`kytran`, `lcars`, `midnight`, `arctic`, `ember`) |
| `KSO_DATA_DIR` | `~/.kytran-system-operations` | Data directory (SQLite DB) |
| `KSO_DEBUG` | `false` | Debug mode |

## Themes

Create a custom theme by adding a JSON file to the `themes/` directory:

```json
{
  "product_name": "My Server Manager",
  "frame_style": "modern",
  "colors": {
    "accent": "#8b5cf6",
    "bg_primary": "#1a1a2e"
  },
  "fonts": {
    "heading": "Inter",
    "body": "Inter"
  }
}
```

Set `KSO_THEME=mytheme` to use it.

## Tech Stack

- **Backend:** Python, Flask
- **Frontend:** Vanilla JS, Chart.js
- **Database:** SQLite (zero-config)
- **System Data:** psutil
- **Auth:** bcrypt + Flask-Login

## ARCHIE integration

For a read-only Systems Operations Center connection, set a distinct `KSO_TELEMETRY_API_KEY` per KSO node and store it in the platform secret store. The platform sends it in `X-KSO-Telemetry-Key` on `GET /api/internal/kso/system-overview`. Scope the route to the approved internal network. The telemetry key grants no access to host command submission, queue status, or results. When the key is unset, the route continues to require the existing platform credential.

ARCHIE platform integrations use KSO's `/api/internal/kso/*` endpoints for host-command submission, result polling, queue status, and system overview. To enable integration, configure the same non-empty `KSO_PLATFORM_API_KEY` in the platform and KSO environment files; Compose passes it into the KSO container. Until then the internal API rejects requests with 401, while KSO itself can still start. Platform requests should use `KSO_INTERNAL_BASE_URL` on the hub mesh. KSO remains the only application container that writes to the host command queue.

## License

Apache 2.0 — [Kytran Empowerment Inc.](https://kytranempowerment.com)

---

<div align="center">

**Built with ❤️ by [Kytran Empowerment](https://kytranempowerment.com)**

</div>


## Deployment profiles

- **Standalone (open source):** core host/stack monitoring works out of the
  box with a local admin account. No hub required — instance-specific
  settings (bind address, fleet hosts, SSO) come from `.env`
  (see `.env.example`); unset means single-node mode.
- **Kytran hub-integrated:** with `KYTRAN_*` set, sign-in delegates to the
  Kytran hub OAuth provider (PKCE authorization-code flow); AI-assisted
  features and compliance/reporting packs are gated by the hub
  subscription tier carried in the token. The gate hooks ship in this
  repo; tier policy itself lives hub-side.
