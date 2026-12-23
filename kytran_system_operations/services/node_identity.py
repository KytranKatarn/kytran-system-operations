"""Node identity for the multi-tenant Operations Center.

Every KSO installation reports who it belongs to so the platform can group
nodes per client organization without guessing:

    KSO_ORG_SLUG        tenant slug this installation serves (default "kytran")
    KSO_NODE_LABEL      human label for this node (e.g. "Citadel - KSO")
    KSO_SUPPORT_OPT_IN  whether remote support sessions may be requested
                        (default false - the client must opt in)
    KSO_VERSION         installed version

Pure function, no Flask import: the overview route passes the result into its
JSON payload and tests exercise it directly.
"""
from __future__ import annotations

import os
from typing import Mapping, Optional

DEFAULT_ORG_SLUG = "kytran"

_TRUTHY = {"1", "true", "yes", "on"}


def _truthy(value: Optional[str]) -> bool:
    return (value or "").strip().lower() in _TRUTHY


def node_identity(environ: Optional[Mapping[str, str]] = None) -> dict:
    """Return this node's identity block for the overview API.

    Always returns the same keys so the Operations Center can rely on them.
    """
    env = environ if environ is not None else os.environ
    return {
        "label": (env.get("KSO_NODE_LABEL") or "").strip(),
        "org_slug": (env.get("KSO_ORG_SLUG") or DEFAULT_ORG_SLUG).strip(),
        "support_opt_in": _truthy(env.get("KSO_SUPPORT_OPT_IN")),
        "version": (env.get("KSO_VERSION") or "1.0.0").strip(),
    }
