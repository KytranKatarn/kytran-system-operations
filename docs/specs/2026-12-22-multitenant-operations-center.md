# Multi-tenant Operations Center - client fleets, connections and support

**Date:** 2026-12-22
**Status:** Design / scoping
**Owner:** Kytran Empowerment
**Related:** Operations Center (`/tools/system-operations/center`),
`kytran_system_operations/services/comfyui_dispatch.py` (fleet discovery pattern),
hub OIDC `product_tiers` claims, hub `oauth_clients` per-node client family.

---

## 1. Goal

KSO is becoming a connected service. The Operations Center is the management
interface: it monitors and manages the owner's fleet today and will manage
**client fleets** next - each client company running its own KSO docker
installation, subscribed via the hub, supported remotely by us.

Deliverables this design covers:

1. **Client (tenant) model** - who a node belongs to, and who may see it.
2. **Connection setup** - how a client's nodes register and authenticate.
3. **Remote support** - a session model with customer approval, time-boxing
   and audit.
4. **Subscription linkage** - tier and entitlement per client from the hub.

## 2. Current state (grounded in code, 2026-12-22)

- Operations Center proxy: `platform_v2/tools/system_operations/proxy_routes.py`
  - `GET /api/hosts` lists active approved `remote_nodes` (single fleet, no tenant scoping).
  - `GET /api/proxy/<node_id>/<endpoint>` proxies read-only endpoints
    (`overview`, `cpu`, `memory`, `disks`, `docker`, `network`, `processes`,
    `services`, `node-health`) to the selected node.
  - Both routes are `@login_required` + `@admin_required`.
- Deployed `remote_nodes` (measured 2026-12-22) already carries tenancy-adjacent
  fields: `user_id`, `namespace_id`, `region`, `tags`, `metadata`,
  `node_role`, `deployment_mode`, plus connection fields `hostname`, `mesh_ip`,
  `port`, `api_key_hash` (credential stored **hashed**), `setup_token`,
  `registration_method`, and capability flags (`comfyui_available`,
  `comfyui_port`, `foocus_*`, `auto1111_*`, `docker_available`). 11 rows today,
  5 active (Citadel agent, Daystrom, Outpost-US, Defiant-246, Runabout-245).
- Per-node OIDC clients already exist at the hub (`kso-citadel`,
  `kso-daystrom`, `kso-outpost`, `kso-245`, `kso-246`, `kso`), and
  `/oauth/userinfo` returns `product_tiers` (per product) + `subscription_tier`.
- KSO nodes expose mesh APIs gated by `X-KSO-Service-Token`
  (`KSO_SERVICE_TOKEN` per node) and the signed host command queue for
  privileged actions.

## 3. Target architecture

### 3.1 Entities

```
organizations            (tenant: id, slug, name, hub_account_id, tier, status)
  └── remote_nodes       (existing table + org_id, support_opt_in, labels)
  └── kso_installations  (one per deployed stack: node_id, version, last_seen)
  └── support_sessions   (audited, approved, time-boxed remote access)
  └── users              (existing platform users; membership org-scoped)
```

- **organizations** mirrors hub accounts (one row per client company). The
  owner's own org is the first row (`org_slug = 'kytran'`).
- **remote_nodes.org_id** (nullable migration, backfilled to the owner org)
  is the isolation key. Existing `user_id` / `namespace_id` / `tags` columns
  stay as-is and can seed the backfill. Every Operations Center query filters
  by the caller's org membership; the owner org sees all only through an
  explicit `support` view (see 3.3), never implicitly.
- **support_opt_in** on the node: whether support sessions may be requested.

### 3.2 Connection setup (client onboarding)

1. Client buys/subscribes via the hub (Stripe) -> `billing_subscriptions`
   row with `module='kso'` and a tier.
2. Hub provisions an OIDC client per KSO installation (pattern exists:
   `oauth_clients` rows `kso-<site>`), and a row in `organizations`.
3. Client runs the KSO docker install (`install.sh` + compose). The node
   registers itself to the hub (`node_sync` / heartbeat pattern already in
   `archie_outpost_sync`) with:
   - `node_id`, `mesh_ip`, `port`, `hostname`
   - an **auth_token** generated at install time (stored 0600 on the node,
     only a hash or the value stored hub-side in `remote_nodes`)
4. Operations Center shows the node under the client's org to that client's
   admins; our staff see it only via the support view/session.

### 3.3 Remote support session model

```
support_sessions(id, org_id, node_id, requested_by, reason,
                 scope,            -- read | command | full
                 status,           -- requested|approved|denied|expired|revoked|closed
                 approved_by, approved_at, expires_at,
                 customer_token,   -- client-visible session reference
                 audit_log JSONB)
```

Lifecycle:

1. Support agent requests a session (reason + scope + duration, e.g. 120 min).
2. The client's admins are notified (hub notification + email/Telegram) and
   approve or deny in their Operations Center ("Support" panel).
3. While approved: our access to that node is permitted and **every call is
   appended to `audit_log`** (endpoint, actor, timestamp, duration).
4. Session auto-expires at `expires_at`, can be revoked instantly by the
   client, and closes with a summary posted to the client.
5. Privileged actions (restart, firewall, storage) continue to flow through
   the signed host command queue - the same HMAC + whitelist channel -
   with the session id attached to each command for traceability.

### 3.4 Authorization rules

| Caller | Nodes visible | Actions |
|--------|---------------|---------|
| Client admin | own org's nodes | read + manage own nodes |
| Client non-admin | none (admin-only stays, owner decision 2026-12-22) | - |
| Kytran staff | none by default; support view while a session is approved | read/command per session scope, fully audited |
| Owner | all, including the support view | all |

`api_list_hosts` and `api_proxy_to_node` gain an org filter and a support
session check; the proxy refuses a node outside the caller's org unless an
approved, unexpired session covers it.

### 3.5 Subscription linkage

- `organizations.tier` is refreshed from hub `/oauth/userinfo`
  (`product_tiers.kso` or `subscription_tier`) on login and via a nightly sync.
- Operations Center features stay tier-gated (professional = KSO business),
  now per organization rather than per platform user.
- Support scope may itself be tier-dependent (e.g. priority support = faster
  session approval SLA), decided later.

## 4. Implementation phases

| Phase | Scope | Files (expected) |
|-------|-------|------------------|
| **P1 - tenant foundation** | `organizations` table + `remote_nodes.org_id` migration; org filter in `api_list_hosts` / `api_proxy_to_node`; tests | platform `proxy_routes.py`, migrations, `tests/` |
| **P2 - connection setup** | self-registration/heartbeat with auth_token; Operations Center "Add node" panel; per-node token display policy | `node_sync` pattern, `proxy_routes.py`, template |
| **P3 - support sessions** | `support_sessions` table; request/approve/deny/revoke routes; audit log; notifications | new `support_routes.py`, template panel, hub notify |
| **P4 - subscription linkage** | org tier sync from hub claims; per-org gating; billing hooks | `subscription_service` patterns, hub client |
| **P5 - client rollout** | first pilot client, onboarding runbook, support SLA doc | docs + runbook |
| **P6 - fleet GPU dispatch** | reuse `comfyui_dispatch.py` per client fleet (already merged) | `services/comfyui_dispatch.py` |

## 5. Security invariants

- A client can never see another client's nodes (org filter on every query, test-enforced).
- Our staff have zero standing access; access exists only inside an approved, audited session.
- Support sessions are time-boxed and revocable by the client at any moment.
- Node tokens are per-node and rotatable (same procedure as the OIDC secret rotation).
- All privileged actions remain behind the HMAC-signed command queue.
- No secrets in git; deployment config stays untracked (mode 600).

## 6. Open questions for the owner

1. Support approval policy: auto-approve during incident windows vs always manual?
2. Support scope tiers (read-only vs command vs full shell-equivalent)?
3. Notification channels for session requests (email, Telegram, in-app)?
4. Per-client pricing and SLA (response times by KSO tier)?
5. Pilot client selection and onboarding form (what the client must provide)?
6. Data retention for `support_sessions.audit_log`?
