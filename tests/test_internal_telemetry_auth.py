from unittest.mock import Mock

from flask import Flask
import pytest

from kytran_system_operations import system_service
from kytran_system_operations.routes import internal_routes


@pytest.fixture
def kso_client(monkeypatch):
    app = Flask(__name__)
    monkeypatch.setenv("KSO_PLATFORM_API_KEY", "test-command-key")
    monkeypatch.setenv("KSO_TELEMETRY_API_KEY", "test-overview-key")
    monkeypatch.setattr(system_service, "get_system_service", lambda: Mock(
        **{"get_overview.return_value": {"cpu": {"usage_percent": 12}}},
    ))
    monkeypatch.setattr(internal_routes, "get_queue_status", lambda: {"available": True})
    internal_routes.register_internal_routes(app)
    return app.test_client()


def test_telemetry_key_only_accesses_overview(kso_client):
    headers = {"X-KSO-Telemetry-Key": "test-overview-key"}
    overview = "/api/internal/kso/system-overview"
    assert kso_client.get(overview, headers=headers).json["data"]["cpu"]["usage_percent"] == 12
    assert kso_client.head(overview, headers=headers).status_code == 200
    assert kso_client.post(overview, headers=headers).status_code == 401
    commands = "/api/internal/kso/host-commands"
    assert kso_client.post(commands, json={"command_type": "test"}, headers=headers).status_code == 401
    assert kso_client.get(commands + "/status", headers=headers).status_code == 401
    assert kso_client.get(commands + "/00000000-0000-0000-0000-000000000000", headers=headers).status_code == 401


def test_legacy_key_and_disabled_telemetry(kso_client, monkeypatch):
    overview = "/api/internal/kso/system-overview"
    assert kso_client.get(overview).status_code == 401
    assert kso_client.get(overview, headers={"X-KSO-Telemetry-Key": "ümlaut"}).status_code == 401
    monkeypatch.delenv("KSO_TELEMETRY_API_KEY")
    assert kso_client.get(overview, headers={"X-KSO-Telemetry-Key": "test-overview-key"}).status_code == 401
    legacy = {"X-KSO-Internal-Key": "test-command-key"}
    assert kso_client.get(overview, headers=legacy).status_code == 200
    assert kso_client.get("/api/internal/kso/host-commands/status", headers=legacy).status_code == 200
