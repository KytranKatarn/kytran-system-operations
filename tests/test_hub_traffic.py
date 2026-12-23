"""Unit tests for hub_client.fetch_traffic_summary (2026-12-23).

The KSO Network tab reads the hub's per-device traffic window through the
standalone API. Pinned here: the payload is returned only on success, the
window and top_n are forwarded, and every failure mode is None (the route then
reports 502) instead of raising into the page.
"""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(
    0,
    os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "kytran_system_operations", "services"
    ),
)

from flask import Flask  # noqa: E402

import hub_client  # noqa: E402


def make_app(**config):
    app = Flask(__name__)
    app.config.update(
        {
            "ARCHIE_HUB_URL": "http://hub.test",
            "ARCHIE_CLIENT_SECRET": "s",
            "ARCHIE_CLIENT_ID": "kso-test",
        }
    )
    app.config.update(config)
    return app


def resp(ok=True, status=200, payload=None, text=""):
    r = MagicMock()
    r.ok = ok
    r.status_code = status
    r.json.return_value = payload or {}
    r.text = text
    return r


class HubTrafficTests(unittest.TestCase):
    def test_success_returns_payload_and_forwards_params(self):
        app = make_app()
        payload = {"success": True, "totals": {"devices": 2}, "devices": [], "window_hours": 6}
        with app.app_context(), patch.object(
            hub_client.requests, "get", return_value=resp(payload=payload)
        ) as get:
            data = hub_client.fetch_traffic_summary(hours=6, top_n=3)
        self.assertEqual(data["totals"]["devices"], 2)
        args, kwargs = get.call_args
        self.assertTrue(args[0].endswith("/api/standalone/traffic-summary"))
        self.assertEqual(kwargs["params"], {"hours": 6, "top_n": 3})

    def test_rejected_request_is_none(self):
        app = make_app()
        with app.app_context(), patch.object(
            hub_client.requests, "get", return_value=resp(ok=False, status=401, text="no")
        ):
            self.assertIsNone(hub_client.fetch_traffic_summary())

    def test_unsuccessful_envelope_is_none(self):
        app = make_app()
        with app.app_context(), patch.object(
            hub_client.requests, "get", return_value=resp(payload={"success": False})
        ):
            self.assertIsNone(hub_client.fetch_traffic_summary())

    def test_malformed_payload_is_none(self):
        app = make_app()
        with app.app_context(), patch.object(
            hub_client.requests, "get",
            return_value=resp(payload={"success": True, "totals": "nope", "devices": []}),
        ):
            self.assertIsNone(hub_client.fetch_traffic_summary())

    def test_payload_is_normalized(self):
        app = make_app()
        payload = {
            "success": True,
            "window_hours": 1,
            "totals": {"bytes_in": "5", "bytes_out": 2},
            "devices": [{"ip": "a"}, "bad", {"ip": "b"}],
        }
        with app.app_context(), patch.object(hub_client.requests, "get", return_value=resp(payload=payload)):
            data = hub_client.fetch_traffic_summary()
        self.assertEqual(data["totals"], {"bytes_in": 5, "bytes_out": 2, "devices": 0})
        self.assertEqual(data["devices"], [{"ip": "a"}, {"ip": "b"}])

    def test_connection_error_is_none(self):
        app = make_app()
        with app.app_context(), patch.object(
            hub_client.requests, "get", side_effect=hub_client.requests.ConnectionError
        ):
            self.assertIsNone(hub_client.fetch_traffic_summary())

    def test_timeout_is_none(self):
        app = make_app()
        with app.app_context(), patch.object(
            hub_client.requests, "get", side_effect=hub_client.requests.Timeout
        ):
            self.assertIsNone(hub_client.fetch_traffic_summary())

    def test_unconfigured_makes_no_request(self):
        app = make_app(ARCHIE_HUB_URL="")
        with app.app_context(), patch.object(hub_client.requests, "get") as get:
            self.assertIsNone(hub_client.fetch_traffic_summary())
        get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
