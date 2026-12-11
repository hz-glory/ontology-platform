"""PostgreSQL acceptance for ontology branches and delta merge."""

from __future__ import annotations

import copy
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ontology import load_document
from odp_db.models import AuditEvent, OntologyBranch, Project, Tenant
from odp_db.ontology_branch_service import (
    BranchNotActive,
    BranchRevisionConflict,
    MergeConflictError,
    OntologyBranchService,
    ProtectedReviewRequired,
)
from odp_db.ontology_service import (
    OntologyService,
    ProtectedProposalReviewRequired,
)

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL branch tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


@dataclass(frozen=True, slots=True)
class Context:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    principal: Principal


@pytest.fixture()
def context() -> Iterator[Context]:
    assert _engine is not None
    with _engine.connect() as connection:
        if not inspect(connection).has_table("ontology_branches"):
            pytest.skip("branch migration is not applied to ODP_TEST_DATABASE_URL")

    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="branch-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
    )
    pack = load_document(PACK_PATH)
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"br-{tenant_id.hex[:10]}", name="Branch Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"br-{project_id.hex[:10]}",
                name="Branch Project",
            )
        )
        session.commit()
        ontology = OntologyService(session)
        ontology.import_pack(project_id, pack, None, principal)
        ontology.publish(project_id, 1, principal)
    try:
        yield Context(tenant_id, project_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM audit_events WHERE tenant_id = :tenant_id"),
                {"tenant_id": tenant_id},
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM tenants WHERE id = :tenant_id"), {"tenant_id": tenant_id}
            )


def _object_type(pack: dict[str, Any], api_name: str) -> dict[str, Any]:
    return next(item for item in pack["spec"]["objectTypes"] if item["apiName"] == api_name)


def test_create_branch_snapshots_published_pack(context: Context) -> None:
    with _session() as session:
        service = OntologyBranchService(session)
        branch = service.create_branch(context.project_id, "Feature A", context.principal)

        assert branch["slug"] == "feature-a"
        assert branch["baseVersion"] == 1
        assert branch["revision"] == 1
        assert branch["status"] == "active"

        listed = service.list_branches(context.project_id, context.principal)
        assert [item["id"] for item in listed] == [branch["id"]]

        draft = service.get_draft(context.project_id, uuid.UUID(branch["id"]), context.principal)
        ontology = OntologyService(session)
        published = ontology.get_version(context.project_id, 1, context.principal)
        assert draft["schema"] == published.schema_json

        audit = session.scalar(
            select(AuditEvent).where(
                AuditEvent.project_id == context.project_id,
                AuditEvent.event_type == "ontology_branch.created",
            )
        )
        assert audit is not None


def test_branch_draft_edit_and_revision_guard(context: Context) -> None:
    with _session() as session:
        service = OntologyBranchService(session)
        branch = service.create_branch(context.project_id, "Edit", context.principal)
        branch_id = uuid.UUID(branch["id"])
        draft = service.get_draft(context.project_id, branch_id, context.principal)

        pack = copy.deepcopy(draft["schema"])
        _object_type(pack, "Order")["description"] = "branch note"
        updated = service.put_draft(context.project_id, branch_id, pack, 1, context.principal)
        assert updated["revision"] == 2

        with pytest.raises(BranchRevisionConflict):
            service.put_draft(context.project_id, branch_id, pack, 1, context.principal)


def test_merge_non_overlapping_edits(context: Context) -> None:
    with _session() as session:
        service = OntologyBranchService(session)
        ontology = OntologyService(session)
        branch = service.create_branch(context.project_id, "Merge", context.principal)
        branch_id = uuid.UUID(branch["id"])

        main_draft = ontology.get_draft(context.project_id, context.principal)
        main_pack = copy.deepcopy(main_draft.schema_json)
        _object_type(main_pack, "Order")["displayName"] = "Main order"
        ontology.put_draft(context.project_id, main_pack, main_draft.revision, context.principal)

        branch_draft = service.get_draft(context.project_id, branch_id, context.principal)
        branch_pack = copy.deepcopy(branch_draft["schema"])
        _object_type(branch_pack, "Order")["description"] = "branch note"
        service.put_draft(context.project_id, branch_id, branch_pack, 1, context.principal)

        main_draft = ontology.get_draft(context.project_id, context.principal)
        result = service.merge(
            context.project_id, branch_id, main_draft.revision, context.principal
        )
        assert result["strategy"] == "safe"

        merged = ontology.get_draft(context.project_id, context.principal)
        order = _object_type(merged.schema_json, "Order")
        assert order["displayName"] == "Main order"
        assert order["description"] == "branch note"

        stored = session.scalar(select(OntologyBranch).where(OntologyBranch.id == branch_id))
        assert stored is not None
        assert stored.status == "merged"
        assert stored.merged_version == merged.version

        with pytest.raises(BranchNotActive):
            service.merge(context.project_id, branch_id, merged.revision, context.principal)


def test_conflicting_edits_are_rejected_and_branch_wins_resolves(context: Context) -> None:
    with _session() as session:
        service = OntologyBranchService(session)
        ontology = OntologyService(session)
        branch = service.create_branch(context.project_id, "Conflict", context.principal)
        branch_id = uuid.UUID(branch["id"])

        main_draft = ontology.get_draft(context.project_id, context.principal)
        main_pack = copy.deepcopy(main_draft.schema_json)
        _object_type(main_pack, "Order")["displayName"] = "main"
        ontology.put_draft(context.project_id, main_pack, main_draft.revision, context.principal)

        branch_draft = service.get_draft(context.project_id, branch_id, context.principal)
        branch_pack = copy.deepcopy(branch_draft["schema"])
        _object_type(branch_pack, "Order")["displayName"] = "branch"
        service.put_draft(context.project_id, branch_id, branch_pack, 1, context.principal)

        plan = service.plan_merge(context.project_id, branch_id, context.principal)
        assert not plan["canMerge"]
        assert plan["conflicts"][0]["path"] == "displayName"

        main_draft = ontology.get_draft(context.project_id, context.principal)
        with pytest.raises(MergeConflictError):
            service.merge(context.project_id, branch_id, main_draft.revision, context.principal)

        result = service.merge(
            context.project_id,
            branch_id,
            main_draft.revision,
            context.principal,
            strategy="branch-wins",
        )
        assert result["strategy"] == "branch-wins"
        merged = ontology.get_draft(context.project_id, context.principal)
        assert _object_type(merged.schema_json, "Order")["displayName"] == "branch"


def test_protected_resource_merge_requires_review(context: Context) -> None:
    pid = context.project_id
    principal = context.principal
    with _session() as session:
        ontology = OntologyService(session)
        draft = ontology.get_draft(pid, principal)
        pack = copy.deepcopy(draft.schema_json)
        pack["spec"]["protectedResources"] = [
            {
                "apiName": "ordersProtected",
                "displayName": "订单受保护资源",
                "resources": {"objectTypes": ["Order"]},
                "requiredRoles": ["owner"],
                "minApprovals": 1,
            }
        ]
        updated = ontology.put_draft(pid, pack, draft.revision, principal)
        published = ontology.publish(pid, updated.revision, principal)
        main_revision = published.draft.revision

        service = OntologyBranchService(session)
        branch = service.create_branch(pid, "Protected edits", principal)
        branch_draft = service.get_draft(pid, branch["id"], principal)
        branch_pack = copy.deepcopy(branch_draft["schema"])
        _object_type(branch_pack, "Order")["properties"].append(
            {
                "apiName": "protectedNote",
                "displayName": "Protected note",
                "dataType": {"type": "string"},
            }
        )
        service.put_draft(pid, branch["id"], branch_pack, branch_draft["revision"], principal)

        plan = service.plan_merge(pid, branch["id"], principal)
        assert plan["protectedResources"][0]["apiName"] == "ordersProtected"

        with pytest.raises(ProtectedReviewRequired):
            service.merge(pid, branch["id"], main_revision, principal)

        review = service.approve_protected_merge(pid, branch["id"], principal)
        assert review["reviewed"] == ["ordersProtected"]

        merged = service.merge(pid, branch["id"], main_revision, principal)
        assert merged["branch"]["status"] == "merged"
        assert session.scalar(
            select(AuditEvent).where(
                AuditEvent.project_id == pid,
                AuditEvent.event_type == "ontology_branch.protected_review",
            )
        ) is not None

        proposal = ontology.submit_publish_proposal(
            pid, merged["mainRevision"], principal, note="protected branch merge"
        )
        assert proposal.status == "pending"
        with pytest.raises(ProtectedProposalReviewRequired):
            ontology.decide_publish_proposal(proposal.id, principal, approve=True)
        ontology.approve_protected_proposal(proposal.id, principal)
        approved = ontology.decide_publish_proposal(proposal.id, principal, approve=True)
        assert approved.status == "approved"


def test_global_branch_plan_covers_all_collections(context: Context) -> None:
    pid = context.project_id
    principal = context.principal
    with _session() as session:
        service = OntologyBranchService(session)
        branch = service.create_branch(pid, "Global review", principal)
        draft = service.get_draft(pid, branch["id"], principal)
        pack = copy.deepcopy(draft["schema"])
        next(
            item for item in pack["spec"]["objectTypes"] if item["apiName"] == "Order"
        )["displayName"] = "Global Order"
        pack["spec"]["explorerCharts"] = [
            {
                "apiName": "orderStatus",
                "displayName": "Order status",
                "objectType": "Order",
                "kind": "bar",
                "groupBy": "status",
                "metric": {"function": "count"},
            }
        ]
        service.put_draft(pid, branch["id"], pack, draft["revision"], principal)

        plan = service.global_plan(pid, branch["id"], principal)
        assert plan["canMerge"]
        entries = {
            (item["collection"], item["apiName"], item["status"])
            for items in plan["collections"].values()
            for item in items
        }
        assert ("objectTypes", "Order", "branch_added") in entries or (
            "objectTypes", "Order", "applied"
        ) in entries
        assert ("explorerCharts", "orderStatus", "branch_added") in entries

        merge_plan = service.plan_merge(pid, branch["id"], principal)
        assert "globalResources" in merge_plan
        assert "explorerCharts" in merge_plan["globalResources"]["collections"]


def test_discard_branch(context: Context) -> None:
    with _session() as session:
        service = OntologyBranchService(session)
        branch = service.create_branch(context.project_id, "Discard", context.principal)
        branch_id = uuid.UUID(branch["id"])

        service.discard_branch(context.project_id, branch_id, context.principal)
        stored = session.scalar(select(OntologyBranch).where(OntologyBranch.id == branch_id))
        assert stored is not None
        assert stored.status == "discarded"
        with pytest.raises(BranchNotActive):
            service.put_draft(
                context.project_id,
                branch_id,
                service.get_draft(context.project_id, branch_id, context.principal)["schema"],
                1,
                context.principal,
            )
