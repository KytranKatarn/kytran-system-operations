"""Support-session traceability on KSO host-command submissions."""

import sys
import types
from unittest.mock import Mock

from flask import Flask
import pytest

# bcrypt is only needed for password hashing at runtime; stub it when the test
# host does not have KSO's full dependency set installed.
try:
    import bcrypt  # noqa: F401
except ImportError:
    _stub = types.ModuleType("bcrypt")
    _stub.hashpw = lambda *a, **kw: b""
    _stub.checkpw = lambda *a, **kw: False
    _stub.gensalt = lambda *a, **kw: b""
    sys.modules["bcrypt"] = _stub

from kytran_system_operations import auth
from kytran_system_operations.routes import core_routes


@pytest.fixture
def client(monkeypatch):
    app = Flask(__name__)
    app.secret_key = "test-secret"
    auth.login_manager.init_app(app)

    monkeypatch.setenv("KSO_SERVICE_TOKEN", "mesh-peer-token")
    fake_db = Mock()
    fake_db.execute.return_value.fetchone.return_value = {
        "id": 1, "username": "admin", "role": "admin",
        "display_name": "Admin", "email": None, "sso_provider": None,
    }
    monkeypatch.setattr(auth, "get_db", lambda: fake_db)
    monkeypatch.setattr(core_routes, "submit_host_command", Mock(return_value="00000000-0000-0000-0000-000000000001"))
    monkeypatch.setattr(core_routes, "audit_log", Mock())

    @auth.login_manager.user_loader
    def _load_user(uid):
        return auth.User(1, "admin", "admin")

    # Register only the host-command submit endpoint needed here.
    app.add_url_rule(
        "/dashboard/api/host-command/submit",
        "api_host_command_submit",
        core_routes.api_host_command_submit,
        methods=["POST"],
    )
    return app.test_client()


def test_support_session_id_is_attached_to_queue_and_audit(client):
    resp = client.post(
        "/dashboard/api/host-command/submit",
        json={"command_type": "firewall_status", "params": {}, "confirm": True, "support_session_id": 42},
        headers={"X-KSO-Service-Token": "mesh-peer-token"},
    )
    assert resp.status_code == 200
    assert resp.json["command_id"] == "00000000-0000-0000-0000-000000000001"
    assert core_routes.submit_host_command.call_args.kwargs["submitted_by"].startswith("session:42/")
    details = core_routes.audit_log.call_args.kwargs["details"]
    assert details["support_session_id"] == 42


def test_invalid_support_session_id_is_rejected(client):
    for bad in (0, -1, True, "42", 2**31):
        resp = client.post(
            "/dashboard/api/host-command/submit",
            json={"command_type": "firewall_status", "params": {}, "confirm": True, "support_session_id": bad},
            headers={"X-KSO-Service-Token": "mesh-peer-token"},
        )
        assert resp.status_code == 400
    core_routes.submit_host_command.assert_not_called()


def test_browser_admin_cannot_spoof_support_session_id(client):
    with client.session_transaction() as sess:
        sess["_user_id"] = "1"
    resp = client.post(
        "/dashboard/api/host-command/submit",
        json={"command_type": "firewall_status", "params": {}, "confirm": True, "support_session_id": 42},
    )
    assert resp.status_code == 403
    core_routes.submit_host_command.assert_not_called()

    # An unauthenticated peer header is likewise refused.
    resp = client.post(
        "/dashboard/api/host-command/submit",
        json={"command_type": "firewall_status", "params": {}, "confirm": True, "support_session_id": 42},
        headers={"X-KSO-Service-Token": "wrong-token"},
    )
    assert resp.status_code in (302, 401, 403)
    core_routes.submit_host_command.assert_not_called()
