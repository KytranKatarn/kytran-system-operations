# Client onboarding - KSO installation for another company

This runbook covers standing up KSO for a client organization so the
Operations Center can manage their fleet and remote support can reach it
with their approval. Design context: `docs/specs/2026-12-22-multitenant-operations-center.md`.

## What the client provides

| Item | Why |
|------|-----|
| A Docker host (Linux, systemd) per KSO node | Runs the KSO container + host agent |
| A Hub account (or company account) at Kytran Empowerment | OIDC login, subscriptions, support approvals |
| Admin contact(s) | Approve support sessions, receive notifications |
| Network path to the hub | Mesh/VPN IP preferred; public IP + port possible |
| SSH/sudo access for install | `install.sh` needs root on their host |

## What we provision

1. **OIDC client** for their installation at the hub (`oauth_clients`,
   pattern `kso-<site>`), with their redirect URI registered.
2. **A `remote_nodes` registration** for each node, grouped under their
   organization, with a per-node API credential (stored hashed).
3. **Hub subscription** (`billing_subscriptions.module = 'kso'`) so
   `/oauth/userinfo` returns `product_tiers.kso` for their admins.
4. **Support opt-in** on their nodes (they choose whether support sessions
   may be requested).

## Client install steps

On each node host, as root:

```bash
# 1. Get the KSO deployment source and runtime config
git clone https://github.com/KytranKatarn/kytran-system-operations.git /opt/archie-products/kso
cd /opt/archie-products/kso

# 2. Runtime config (.env - never commit)
#    Values from the provisioning ticket:
#      KSO_SECRET_KEY, KYTRAN_CLIENT_ID, KYTRAN_CLIENT_SECRET,
#      KYTRAN_REDIRECT_URI, KSO_ARCHIE_HUB_URL,
#      KSO_NODE_LABEL, KSO_ORG_SLUG, KSO_SUPPORT_OPT_IN

# 3. Host agent (collector + command queue worker)
sudo deploy/host-agent/install.sh

# 4. KSO container
docker compose up -d --build
```

Environment reference (all node identity values are optional):

| Variable | Default | Meaning |
|----------|---------|---------|
| `KSO_ORG_SLUG` | `kytran` | Tenant slug reported to the Operations Center |
| `KSO_NODE_LABEL` | `""` | Human label, e.g. `ACME - datacenter-1 - KSO` |
| `KSO_SUPPORT_OPT_IN` | `false` | Client consents to support-session requests |
| `KSO_VERSION` | `1.0.0` | Reported version |

## Verification

```bash
# Node identity reported by the overview API (admin session required)
curl -s http://127.0.0.1:8085/dashboard/api/overview | python3 -m json.tool | grep -A5 '"node"'

# Operations Center sees the node under the client org
open https://platform.kytranempowerment.com/tools/system-operations/center

# Support session flow (client side): request appears, client admin approves
```

## Support session policy (client-facing summary)

- We have **no standing access**; every session is requested, approved by
  their admins, time-boxed and fully audited.
- Scope is `read` or `command` (whitelisted actions through the signed queue)
  - never an unrestricted shell in v1.
- They can revoke at any time; an emergency break-glass session is capped at
  30-60 minutes, loudly notified, and reviewed afterwards.

## Offboarding

1. Deactivate their `remote_nodes` rows and revoke the OIDC client.
2. Rotate any shared secrets that touched their nodes.
3. Confirm no approved support sessions remain open.
