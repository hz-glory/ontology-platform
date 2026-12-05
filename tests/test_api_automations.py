"""API contract for FDE automation management (R3+)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_automation_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.automation_service import AutomationDisabled, AutomationNotFound

PROJECT_ID = uuid.uuid4()


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


class FakeService:
    def list_automations(self, project_id: uuid.UUID) -> list[dict[str, object]]:
        return [{"apiName": "refundOps", "runtime": {"paused": False, "silenced": False}}]

    def history(
        self,
        project_id: uuid.UUID,
        name: str,
        principal: Principal,
        *,
        limit: int = 50,
    ) -> list[dict[str, object]]:
        return [{"eventType": "automation.triggered", "primaryKey": "RF-1"}]

    def run_named(
        self, project_id: uuid.UUID, name: str, principal: Principal
    ) -> dict[str, object]:
        return {"apiName": name, "triggered": 1, "triggeredBy": principal.subject}

    def pause(
        self,
        project_id: uuid.UUID,
        name: str,
        principal: Principal,
        *,
        until: str | None,
        silence: bool = False,
    ) -> dict[str, object]:
        return {"apiName": name, "paused": not silence, "silence": silence, "until": until}

    def resume(
        self, project_id: uuid.UUID, name: str, principal: Principal
    ) -> dict[str, object]:
        return {"apiName": name, "paused": False, "silence": False}


def _override(service: FakeService) -> None:
    app.dependency_overrides[get_principal] = lambda: Principal(
        subject="api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
    )
    app.dependency_overrides[get_automation_service] = lambda: service


def test_automation_management_endpoints(client: TestClient) -> None:
    _override(FakeService())
    base = f"/api/v1/projects/{PROJECT_ID}/automations"

    response = client.get(base)
    assert response.status_code == 200
    assert response.json()["items"][0]["apiName"] == "refundOps"

    response = client.get(f"{base}/refundOps/history")
    assert response.status_code == 200
    assert response.json()["items"][0]["eventType"] == "automation.triggered"

    response = client.post(f"{base}/refundOps/run")
    assert response.status_code == 200
    assert response.json()["triggeredBy"] == "api-test"

    response = client.post(f"{base}/refundOps/pause?silence=true&until=2026-12-31T00:00:00Z")
    assert response.status_code == 200
    assert response.json()["silence"] is True

    response = client.post(f"{base}/refundOps/resume")
    assert response.status_code == 200
    assert response.json()["paused"] is False


def test_automation_not_found_error_envelope(client: TestClient) -> None:
    class Missing(FakeService):
        def run_named(self, project_id: uuid.UUID, name: str, principal: Principal) -> None:
            raise AutomationNotFound(name)

    _override(Missing())
    response = client.post(f"/api/v1/projects/{PROJECT_ID}/automations/missing/run")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "AUTOMATION_NOT_FOUND"


def test_automation_disabled_error_envelope(client: TestClient) -> None:
    class Disabled(FakeService):
        def run_named(self, project_id: uuid.UUID, name: str, principal: Principal) -> None:
            raise AutomationDisabled(name)

    _override(Disabled())
    response = client.post(f"/api/v1/projects/{PROJECT_ID}/automations/refundOps/run")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "AUTOMATION_DISABLED"
