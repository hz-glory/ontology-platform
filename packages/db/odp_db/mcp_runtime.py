"""MCP tool registry and runtime.

The registry is derived from the project's published ontology so agents see the
same object types, links, and action contracts as the REST API. Every tool call
goes through the existing ``odp_db`` services; this module only adds the MCP
call-audit row after an action tool completes.
"""

from __future__ import annotations

import copy
import logging
import uuid
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any, Literal

from odp_core.auth import AuthenticationError, AuthorizationError, Principal
from odp_core.enums import BUILDER_ROLES, GrantScope, Role
from odp_db.action_service import ActionExecutionView, ActionService
from odp_db.embedding_service import SemanticSearchService
from odp_db.knowledge_page_service import KnowledgePageService
from odp_db.models import AuditEvent, Project
from odp_db.object_service import (
    ObjectFilter,
    ObjectService,
    ObjectSort,
    ObjectView,
)
from odp_db.ontology_service import (
    ActionTypeIndex,
    LinkTypeIndex,
    ObjectTypeIndex,
    OntologyNotPublished,
    OntologyService,
    OntologyServiceError,
)

logger = logging.getLogger(__name__)

_FILTER_OPERATORS = ("eq", "neq", "in", "contains", "gt", "lt")
_SORT_DIRECTIONS = ("asc", "desc")
_MAX_LIMIT = 200
_MAX_IDEMPOTENCY_KEY_LENGTH = 255
_DESTRUCTIVE_RISK_TIERS = frozenset({"high", "critical"})
_OPERATOR_ROLES = frozenset({Role.OWNER, Role.ADMIN, Role.BUILDER, Role.OPERATOR})

BUILDER_TOOL_NAMES = (
    "get_ontology_draft",
    "update_ontology_draft",
    "validate_ontology_draft",
    "diff_ontology_draft",
    "submit_publish_proposal",
    "list_publish_proposals",
)


def _is_builder(principal: Principal) -> bool:
    return bool(principal.roles & BUILDER_ROLES) or (
        GrantScope.ONTOLOGY_WRITE_DRAFT.value in principal.grant_scopes
    )


def _object_type_primary_key(row: ObjectTypeIndex) -> str:
    return str(row.config_json.get("primaryKey") or "id")


class McpToolFailure(Exception):
    """A structured, agent-readable tool failure."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        details: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or []

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "details": copy.deepcopy(self.details),
        }


@dataclass(frozen=True, slots=True)
class McpTool:
    """One discoverable MCP tool."""

    name: str
    title: str
    description: str
    input_schema: dict[str, Any] = field(
        default_factory=lambda: {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        }
    )
    read_only: bool = True
    action_type: str | None = None
    destructive: bool = False
    idempotent: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "inputSchema": copy.deepcopy(self.input_schema),
            "annotations": {
                "title": self.title,
                "readOnlyHint": self.read_only,
                "destructiveHint": self.destructive,
                "idempotentHint": self.idempotent,
                "openWorldHint": False,
            },
        }


class McpRuntime:
    """Project-scoped tool execution over published ontology data."""

    def __init__(self, session: Any) -> None:
        self._session = session
        self._ontology = OntologyService(session)
        self._objects = ObjectService(session)
        self._actions = ActionService(session)
        self._semantic = SemanticSearchService(session)

    # ------------------------------------------------------------------
    # Discovery
    # ------------------------------------------------------------------

    def list_tools(self, project_id: uuid.UUID, principal: Principal) -> list[McpTool]:
        """Return read tools plus enabled action tools from the published ontology."""

        object_types: list[ObjectTypeIndex] = []
        actions: list[ActionTypeIndex] = []
        try:
            object_types = self._ontology.list_object_types(project_id, principal)
            actions = self._ontology.list_action_types(project_id, principal)
        except OntologyNotPublished:
            pass

        object_names = ", ".join(row.api_name for row in object_types)
        action_names = ", ".join(row.api_name for row in actions)
        object_hint = f" Published object types: {object_names}." if object_names else ""
        action_hint = f" Published action types: {action_names}." if action_names else ""

        tools = [
            McpTool(
                name="list_object_types",
                title="List object types",
                description=(
                    "List the published object types in this project's ontology. "
                    "Use this first when you do not know the schema."
                    f"{object_hint}"
                ),
                input_schema=_schema({}),
            ),
            McpTool(
                name="describe_object_type",
                title="Describe object type",
                description=(
                    "Describe one published object type: primary key, title key, "
                    "properties, relationships, and actions."
                    f"{object_hint}"
                ),
                input_schema=_schema(
                    {
                        "objectType": {
                            "type": "string",
                            "description": "Object type API name, for example SalesOrder.",
                        }
                    },
                    required=["objectType"],
                ),
            ),
            McpTool(
                name="query_objects",
                title="Query objects",
                description=(
                    "Query object instances with optional keyword search, filters, "
                    "sorting, and pagination. This tool is read-only."
                    f"{object_hint}"
                ),
                input_schema=_schema(
                    {
                        "objectType": {
                            "type": "string",
                            "description": "Object type API name.",
                        },
                        "query": {
                            "type": "string",
                            "description": (
                                "Case-insensitive keyword search across title, primary key, "
                                "and text properties."
                            ),
                        },
                        "filters": {
                            "type": "array",
                            "maxItems": 5,
                            "items": _schema(
                                {
                                    "property": {"type": "string"},
                                    "operator": {"type": "string", "enum": list(_FILTER_OPERATORS)},
                                    "value": {
                                        "type": "string",
                                        "description": "Filter value; 'in' accepts comma-separated values.",
                                    },
                                },
                                required=["property", "operator", "value"],
                            ),
                        },
                        "sorts": {
                            "type": "array",
                            "maxItems": 2,
                            "items": _schema(
                                {
                                    "property": {"type": "string"},
                                    "direction": {
                                        "type": "string",
                                        "enum": list(_SORT_DIRECTIONS),
                                        "default": "asc",
                                    },
                                },
                                required=["property"],
                            ),
                        },
                        "limit": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": _MAX_LIMIT,
                            "default": 50,
                        },
                        "offset": {"type": "integer", "minimum": 0, "default": 0},
                    },
                    required=["objectType"],
                ),
            ),
            McpTool(
                name="get_object",
                title="Get object",
                description=(
                    "Get one object instance by object type and primary key, including "
                    "all of its property values and revision."
                ),
                input_schema=_schema(
                    {
                        "objectType": {"type": "string"},
                        "primaryKey": {"type": "string"},
                    },
                    required=["objectType", "primaryKey"],
                ),
            ),
            McpTool(
                name="semantic_search",
                title="Semantic search",
                description=(
                    "Retrieve object instances by meaning with hybrid ranking: FDE-"
                    "configured business concepts expand the query, then vector and "
                    "tsvector/BM25 results are fused by reciprocal rank. Best for fuzzy "
                    "business questions such as '表面划伤的缺陷'. Set mode to 'vector' "
                    "or 'bm25' for a single signal. Requires the object type to be "
                    "indexed first for vector/hybrid; falls back to query_objects when "
                    "the index is empty."
                ),
                input_schema=_schema(
                    {
                        "objectType": {
                            "type": "string",
                            "description": "Object type API name.",
                        },
                        "query": {
                            "type": "string",
                            "description": "Natural-language query text.",
                        },
                        "limit": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": 100,
                            "default": 10,
                        },
                        "minScore": {
                            "type": "number",
                            "minimum": 0,
                            "maximum": 1,
                            "description": "Minimum fused score to keep (0-1).",
                        },
                        "mode": {
                            "type": "string",
                            "enum": ["hybrid", "vector", "bm25"],
                            "default": "hybrid",
                            "description": "Ranking mode; hybrid fuses vector and BM25.",
                        },
                    },
                    required=["objectType", "query"],
                ),
            ),
            McpTool(
                name="ontology_search",
                title="Search governed business knowledge",
                description=(
                    "Retrieve certified business definitions (knowledge pages) from the "
                    "published ontology. Returns the definition and its source references "
                    "so answers can cite the same term other agents use."
                ),
                input_schema=_schema(
                    {
                        "query": {"type": "string", "description": "Business question or term."},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 10},
                    },
                    required=["query"],
                ),
            ),
            McpTool(
                name="ontology_submit_feedback",
                title="Submit knowledge feedback",
                description=(
                    "Report whether a retrieved knowledge page was useful. Feedback is "
                    "audited and shown to FDE stewards; it never changes the ontology directly."
                ),
                input_schema=_schema(
                    {
                        "apiName": {"type": "string"},
                        "useful": {"type": "boolean"},
                        "note": {"type": "string"},
                    },
                    required=["apiName", "useful"],
                ),
            ),
            McpTool(
                name="ontology_create_page",
                title="Contribute a knowledge draft",
                description=(
                    "Create a DRAFT knowledge page from what the agent learned. It is written "
                    "to the ontology draft only and requires human review/certification before "
                    "it becomes visible to other agents."
                ),
                input_schema=_schema(
                    {
                        "apiName": {"type": "string"},
                        "displayName": {"type": "string"},
                        "body": {"type": "string"},
                        "synonyms": {"type": "array", "items": {"type": "string"}},
                        "source": {"type": "string"},
                        "sourceRefs": {"type": "array", "items": {"type": "string"}},
                    },
                    required=["apiName", "displayName", "body"],
                ),
            ),
            McpTool(
                name="list_links",
                title="List links",
                description=(
                    "List linked objects for one instance. Omit linkType to return "
                    "links of every link type that touches this object type."
                ),
                input_schema=_schema(
                    {
                        "objectType": {"type": "string"},
                        "primaryKey": {"type": "string"},
                        "linkType": {
                            "type": "string",
                            "description": "Optional link type API name.",
                        },
                        "direction": {
                            "type": "string",
                            "enum": ["outgoing", "incoming"],
                            "description": "Optional direction relative to the object.",
                        },
                        "limit": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": _MAX_LIMIT,
                            "default": 50,
                        },
                        "offset": {"type": "integer", "minimum": 0, "default": 0},
                    },
                    required=["objectType", "primaryKey"],
                ),
            ),
            McpTool(
                name="list_actions",
                title="List actions",
                description=(
                    "List published action contracts, their target object types, "
                    "risk tiers, and MCP tool names."
                    f"{action_hint}"
                ),
                input_schema=_schema({}),
            ),
            McpTool(
                name="describe_action",
                title="Describe action",
                description=(
                    "Return the full contract for one action: parameters JSON Schema, "
                    "rules, submission criteria, approvals, permissions, and side effects."
                    f"{action_hint}"
                ),
                input_schema=_schema(
                    {"actionType": {"type": "string"}},
                    required=["actionType"],
                ),
            ),
            McpTool(
                name="get_action_execution",
                title="Get action execution",
                description=(
                    "Get one action execution record by ID, including status, target, "
                    "parameters, result, error, and approval state."
                ),
                input_schema=_schema(
                    {"executionId": {"type": "string", "format": "uuid"}},
                    required=["executionId"],
                ),
            ),
            McpTool(
                name="list_audit_events",
                title="List audit events",
                description=(
                    "List audit events for one object instance, newest first. Use this "
                    "to verify what changed after an action."
                ),
                input_schema=_schema(
                    {
                        "objectType": {"type": "string"},
                        "primaryKey": {"type": "string"},
                        "limit": {
                            "type": "integer",
                            "minimum": 1,
                            "maximum": 200,
                            "default": 20,
                        },
                    },
                    required=["objectType", "primaryKey"],
                ),
            ),
        ]

        names = {tool.name for tool in tools}

        # Object write tools (PRD §5.12 P1 "Agent 数据录入"): surfaced only to
        # principals whose roles already allow object writes; the service
        # layer still gates every call.
        if not principal.roles.isdisjoint(_OPERATOR_ROLES):
            object_types_hint = "; ".join(
                f"{row.api_name} (primaryKey {_object_type_primary_key(row)})"
                for row in object_types
            )
            tools.append(
                McpTool(
                    name="create_object",
                    title="Create object",
                    description=(
                        "Create one object instance of a published object type. "
                        "Use when an agent needs to record new data (data entry). "
                        "The data payload must match the object type schema — call "
                        "describe_object_type first for the field list. Writes are "
                        "audited and idempotent via idempotencyKey."
                        f" Published object types: {object_types_hint}."
                        " Example: create_object {objectType: 'SalesOrder', data: "
                        "{orderId: 'O-100', ...}, idempotencyKey: 'key-1'}."
                    ),
                    input_schema=_schema(
                        {
                            "objectType": {
                                "type": "string",
                                "description": "Object type API name, for example SalesOrder.",
                            },
                            "data": {
                                "type": "object",
                                "description": (
                                    "Property values keyed by property API name; must "
                                    "satisfy the published schema including the "
                                    "primary key."
                                ),
                            },
                            "idempotencyKey": {
                                "type": "string",
                                "minLength": 8,
                                "description": (
                                    "Client-generated key; repeating the same key with "
                                    "the same payload returns the original result "
                                    "instead of creating a duplicate."
                                ),
                            },
                        },
                        required=["objectType", "data", "idempotencyKey"],
                    ),
                    read_only=False,
                ),
            )
            tools.append(
                McpTool(
                    name="update_object",
                    title="Update object",
                    description=(
                        "Update one object instance of a published object type with an "
                        "optimistic-concurrency check (expectedRevision). Use when an "
                        "agent needs to correct or complete existing data; omitted "
                        "properties keep their values. Writes are audited and "
                        "idempotent via idempotencyKey."
                        f" Published object types: {object_types_hint}."
                        " Example: update_object {objectType: 'SalesOrder', "
                        "primaryKey: 'O-100', data: {status: 'confirmed'}, "
                        "expectedRevision: 3, idempotencyKey: 'key-2'}."
                    ),
                    input_schema=_schema(
                        {
                            "objectType": {
                                "type": "string",
                                "description": "Object type API name, for example SalesOrder.",
                            },
                            "primaryKey": {
                                "type": "string",
                                "description": "Primary key of the target object.",
                            },
                            "data": {
                                "type": "object",
                                "description": (
                                    "Property values keyed by property API name; "
                                    "omitted properties keep their current values."
                                ),
                            },
                            "expectedRevision": {
                                "type": "integer",
                                "minimum": 1,
                                "description": (
                                    "Current revision of the object (get_object returns "
                                    "it); a mismatch returns a 409 VERSION_CONFLICT."
                                ),
                            },
                            "idempotencyKey": {
                                "type": "string",
                                "minLength": 8,
                                "description": (
                                    "Client-generated key; repeating the same key with "
                                    "the same payload returns the original result."
                                ),
                            },
                        },
                        required=[
                            "objectType",
                            "primaryKey",
                            "data",
                            "expectedRevision",
                            "idempotencyKey",
                        ],
                    ),
                    read_only=False,
                ),
            )
            names.update({"create_object", "update_object"})

        for action in actions:
            tool = self._action_tool(project_id, action, principal)
            if tool is None:
                continue
            if tool.name in names:
                logger.warning(
                    "mcp.action_tool_name_collision",
                    extra={"tool": tool.name, "actionType": action.api_name},
                )
                continue
            tools.append(tool)
            names.add(tool.name)

        if _is_builder(principal):
            tools.extend(self._builder_tools())
        return tools

    def _builder_tools(self) -> list[McpTool]:
        """Tools for the FDE builder profile; publishing is deliberately absent."""

        revision = {
            "expectedRevision": {
                "type": "integer",
                "minimum": 1,
                "description": "Current draft revision; a mismatch returns VERSION_CONFLICT.",
            }
        }
        return [
            McpTool(
                name="get_ontology_draft",
                title="Get ontology draft",
                description=(
                    "Read the current editable ontology draft pack and its revision. "
                    "Builder profile only; it never publishes anything."
                ),
                input_schema=_schema({}),
            ),
            McpTool(
                name="update_ontology_draft",
                title="Update ontology draft",
                description=(
                    "Replace the current draft with a complete ontology pack using an "
                    "expectedRevision optimistic lock. Changes stay in draft until a "
                    "human owner/admin publishes them."
                ),
                input_schema=_schema(
                    {
                        "pack": {"type": "object", "description": "Complete ontology pack."},
                        **revision,
                    },
                    required=["pack", "expectedRevision"],
                ),
                read_only=False,
            ),
            McpTool(
                name="validate_ontology_draft",
                title="Validate ontology draft",
                description=(
                    "Run schema, semantic, and publish-compatibility validation on the "
                    "current draft without changing it."
                ),
                input_schema=_schema({}),
            ),
            McpTool(
                name="diff_ontology_draft",
                title="Diff ontology draft",
                description=(
                    "Compare the current draft with the latest published ontology and "
                    "return the grouped resource diff."
                ),
                input_schema=_schema({}),
            ),
            McpTool(
                name="submit_publish_proposal",
                title="Submit publish proposal",
                description=(
                    "Submit the current draft as a pending publish proposal for a human "
                    "owner/admin to approve. This tool cannot publish the ontology."
                ),
                input_schema=_schema(
                    {
                        **revision,
                        "note": {"type": "string", "description": "Change summary for reviewers."},
                    },
                    required=["expectedRevision"],
                ),
                read_only=False,
            ),
            McpTool(
                name="list_publish_proposals",
                title="List publish proposals",
                description="List publish proposals and their review status for this project.",
                input_schema=_schema({}),
            ),
        ]

    def _action_tool(
        self,
        project_id: uuid.UUID,
        action: ActionTypeIndex,
        principal: Principal,
    ) -> McpTool | None:
        """Build the MCP tool for one action projection, or ``None`` if disabled."""

        projection = _action_mcp_projection(action.config_json)
        name = projection["toolName"]
        if not projection["enabled"] or not name:
            return None
        try:
            contract = self._actions.get_contract(project_id, action.api_name, principal)
        except OntologyServiceError:
            logger.warning(
                "mcp.action_tool_contract_unavailable",
                extra={"actionType": action.api_name},
                exc_info=True,
            )
            return None

        description = (
            projection["description"]
            or contract.description
            or f"Execute the {contract.display_name} action."
        )
        if contract.requires_approval:
            description = (
                f"{description.rstrip()} This action requires human approval: the call "
                "creates a proposal and returns ``proposal: true`` until an approver "
                "completes it."
            )
        return McpTool(
            name=name,
            title=contract.display_name,
            description=description,
            input_schema=_action_input_schema(contract.parameter_schema),
            read_only=False,
            action_type=contract.action_type,
            destructive=contract.risk_tier in _DESTRUCTIVE_RISK_TIERS,
            idempotent=True,
        )

    # ------------------------------------------------------------------
    # Dispatch
    # ------------------------------------------------------------------

    def call_tool(
        self,
        project_id: uuid.UUID,
        name: str,
        arguments: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        """Execute one tool and return a JSON-serializable payload."""

        try:
            handler = _HANDLERS.get(name)
            if handler is not None:
                return handler(self, project_id, arguments, principal)
            return self._call_action_tool(project_id, name, arguments, principal)
        except McpToolFailure:
            raise
        except (AuthenticationError, AuthorizationError) as exc:
            raise McpToolFailure(
                getattr(exc, "code", "FORBIDDEN"),
                exc.message,
            ) from exc
        except OntologyServiceError as exc:
            raise McpToolFailure(exc.code, exc.message, details=exc.details) from exc

    def _call_action_tool(
        self,
        project_id: uuid.UUID,
        name: str,
        arguments: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        """Execute an action tool through the existing action runtime."""

        tool: McpTool | None = None
        for candidate in self.list_tools(project_id, principal):
            if candidate.name == name and candidate.action_type is not None:
                tool = candidate
                break
        if tool is None or tool.action_type is None:
            raise McpToolFailure(
                "TOOL_NOT_FOUND",
                f"unknown MCP tool: {name}",
                details=[{"name": name}],
            )

        idempotency_key = _require_idempotency_key(arguments)
        parameters = {key: value for key, value in arguments.items() if key != "idempotencyKey"}
        execution = self._actions.execute(
            project_id,
            tool.action_type,
            parameters,
            principal,
            idempotency_key=idempotency_key,
        )
        payload = {
            "tool": name,
            "actionType": tool.action_type,
            "proposal": execution.status == "pending_approval",
            "execution": execution.to_dict(),
        }
        self._record_tool_call(
            project_id,
            principal,
            tool_name=name,
            action_type=tool.action_type,
            execution=execution,
            idempotency_key=idempotency_key,
        )
        return payload

    # ------------------------------------------------------------------
    # Builder profile
    # ------------------------------------------------------------------
    @staticmethod
    def _builder_guard(principal: Principal) -> None:
        if not _is_builder(principal):
            raise McpToolFailure(
                "BUILDER_PROFILE_REQUIRED",
                "this tool requires a builder role or an ontology:write_draft grant",
            )

    @staticmethod
    def _required_revision(arguments: dict[str, Any]) -> int:
        value = arguments.get("expectedRevision")
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise McpToolFailure(
                "INVALID_ARGUMENTS",
                "expectedRevision must be a positive integer",
                details=[{"field": "expectedRevision"}],
            )
        return value

    def _get_ontology_draft(
        self,
        project_id: uuid.UUID,
        arguments: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        self._builder_guard(principal)
        draft = self._ontology.get_draft(project_id, principal)
        return {
            "tool": "get_ontology_draft",
            "draftRevision": draft.revision,
            "changeSummary": draft.change_summary,
            "schema": copy.deepcopy(draft.schema_json),
        }

    def _update_ontology_draft(
        self,
        project_id: uuid.UUID,
        arguments: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        self._builder_guard(principal)
        pack = arguments.get("pack")
        if not isinstance(pack, dict):
            raise McpToolFailure(
                "INVALID_ARGUMENTS",
                "pack must be a complete ontology pack object",
                details=[{"field": "pack"}],
            )
        revision = self._required_revision(arguments)
        updated = self._ontology.put_draft(project_id, pack, revision, principal)
        self._record_builder_tool_call(
            project_id,
            principal,
            tool_name="update_ontology_draft",
            metadata={"draftRevision": updated.revision},
        )
        return {"tool": "update_ontology_draft", "draftRevision": updated.revision}

    def _validate_ontology_draft(
        self,
        project_id: uuid.UUID,
        arguments: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        self._builder_guard(principal)
        result = self._ontology.validate_draft(project_id, principal)
        return {"tool": "validate_ontology_draft", **result.to_dict()}

    def _diff_ontology_draft(
        self,
        project_id: uuid.UUID,
        arguments: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        self._builder_guard(principal)
        diff = self._ontology.diff_draft(project_id, principal)
        return {"tool": "diff_ontology_draft", **diff.to_dict()}

    def _submit_publish_proposal(
        self,
        project_id: uuid.UUID,
        arguments: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        self._builder_guard(principal)
        revision = self._required_revision(arguments)
        note = arguments.get("note")
        proposal = self._ontology.submit_publish_proposal(
            project_id,
            revision,
            principal,
            note=note if isinstance(note, str) else None,
        )
        self._record_builder_tool_call(
            project_id,
            principal,
            tool_name="submit_publish_proposal",
            metadata={"proposalId": str(proposal.id), "status": proposal.status},
        )
        return {"tool": "submit_publish_proposal", "published": False, **proposal.to_dict()}

    def _list_publish_proposals(
        self,
        project_id: uuid.UUID,
        arguments: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        self._builder_guard(principal)
        proposals = self._ontology.list_publish_proposals(project_id, principal)
        return {
            "tool": "list_publish_proposals",
            "items": [proposal.to_dict() for proposal in proposals],
        }

    def _record_builder_tool_call(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        tool_name: str,
        metadata: dict[str, Any],
    ) -> None:
        try:
            project = self._session.get(Project, project_id)
            if project is None:
                return
            self._session.add(
                AuditEvent(
                    tenant_id=project.tenant_id,
                    project_id=project.id,
                    actor_type=principal.actor_type.value,
                    actor_id=principal.actor_id,
                    grant_id=principal.grant_id,
                    event_type="mcp.tool_called",
                    resource_type="ontology_draft",
                    resource_id=tool_name,
                    event_metadata={"tool": tool_name, **metadata},
                )
            )
            self._session.commit()
        except Exception:
            logger.exception("mcp.tool_called_audit_failed", extra={"tool": tool_name})
            with suppress(Exception):
                self._session.rollback()

    def _record_tool_call(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        tool_name: str,
        action_type: str,
        execution: ActionExecutionView,
        idempotency_key: str,
    ) -> None:
        """Write the MCP audit row; failures never change the action outcome."""

        try:
            project = self._session.get(Project, project_id)
            if project is None:
                return
            self._session.add(
                AuditEvent(
                    tenant_id=project.tenant_id,
                    project_id=project.id,
                    actor_type=principal.actor_type.value,
                    actor_id=principal.actor_id,
                    grant_id=principal.grant_id,
                    event_type="mcp.tool_called",
                    resource_type="action_execution",
                    resource_id=str(execution.id),
                    event_metadata={
                        "tool": tool_name,
                        "actionType": action_type,
                        "executionId": str(execution.id),
                        "status": execution.status,
                        "proposal": execution.status == "pending_approval",
                        "idempotencyKey": idempotency_key,
                    },
                )
            )
            self._session.commit()
        except Exception:
            logger.exception(
                "mcp.tool_called_audit_failed",
                extra={"tool": tool_name, "actionType": action_type},
            )
            with suppress(Exception):
                self._session.rollback()

    def _record_data_tool_call(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        tool_name: str,
        object_type: str,
        view: ObjectView,
        idempotency_key: str,
    ) -> None:
        """MCP audit row for object write tools; failures never change the write."""

        try:
            project = self._session.get(Project, project_id)
            if project is None:
                return
            self._session.add(
                AuditEvent(
                    tenant_id=project.tenant_id,
                    project_id=project.id,
                    actor_type=principal.actor_type.value,
                    actor_id=principal.actor_id,
                    grant_id=principal.grant_id,
                    event_type="mcp.tool_called",
                    resource_type="object",
                    resource_id=str(view.id),
                    event_metadata={
                        "tool": tool_name,
                        "objectType": object_type,
                        "primaryKey": view.primary_key,
                        "revision": view.revision,
                        "idempotencyKey": idempotency_key,
                    },
                )
            )
            self._session.commit()
        except Exception:
            logger.exception(
                "mcp.tool_called_audit_failed",
                extra={"tool": tool_name, "objectType": object_type},
            )
            with suppress(Exception):
                self._session.rollback()

    # ------------------------------------------------------------------
    # Tool implementations
    # ------------------------------------------------------------------

    def _list_object_types(
        self,
        project_id: uuid.UUID,
        arguments: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        _reject_arguments(arguments)
        rows = self._ontology.list_object_types(project_id, principal)
        return {
            "objectTypes": [
                {
                    "apiName": row.api_name,
                    "displayName": _string(row.config_json.get("displayName")) or row.api_name,
                    "pluralDisplayName": _string(row.config_json.get("pluralDisplayName")),
                    "description": _string(row.config_json.get("description")),
                    "primaryKey": row.primary_key,
                    "titleKey": row.title_key,
                    "propertyCount": len(_properties(row.config_json)),
                    "mcpToolName": _object_mcp_tool(row.config_json),
                }
                for row in rows
            ]
        }

    def _describe_object_type(
        self,
        project_id: uuid.UUID,
        arguments: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        object_type = _require_string(arguments, "objectType")
        _reject_unknown(arguments, {"objectType"})
        row = self._ontology.get_object_type(project_id, object_type, principal)
        links = self._ontology.list_link_types(project_id, principal)
        actions = self._ontology.list_action_types(project_id, principal)
        config = row.config_json

        relation_rows = []
        for link in links:
            if object_type not in {link.from_type, link.to_type}:
                continue
            relation_rows.append(_link_summary(link, object_type))

        return {
            "apiName": row.api_name,
            "displayName": _string(config.get("displayName")) or row.api_name,
            "pluralDisplayName": _string(config.get("pluralDisplayName")),
            "description": _string(config.get("description")),
            "status": _string(config.get("status")),
            "primaryKey": row.primary_key,
            "titleKey": row.title_key,
            "properties": [_property_summary(item) for item in _properties(config)],
            "links": relation_rows,
            "actions": [
                _action_summary(action)
                for action in actions
                if action.target_object_type == object_type
            ],
            "mcpToolName": _object_mcp_tool(config),
        }

    def _query_objects(
        self,
        project_id: uuid.UUID,
        arguments: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        object_type = _require_string(arguments, "objectType")
        _reject_unknown(
            arguments,
            {"objectType", "query", "filters", "sorts", "limit", "offset"},
        )
        query = _optional_string(arguments, "query")
        limit = _optional_int(arguments, "limit", default=50)
        offset = _optional_int(arguments, "offset", default=0)
        filters = tuple(_parse_filters(arguments.get("filters")))
        sorts = tuple(_parse_sorts(arguments.get("sorts")))
        page = self._objects.list_objects(
            project_id,
            object_type,
            principal,
            limit=limit,
            offset=offset,
            query=query,
            filters=filters,
            sorts=sorts,
        )
        return {
            "objectType": object_type,
            "total": page.total,
            "limit": page.limit,
            "offset": page.offset,
            "items": [item.to_dict() for item in page.items],
        }

    def _get_object(
        self,
        project_id: uuid.UUID,
        arguments: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        object_type = _require_string(arguments, "objectType")
        primary_key = _require_string(arguments, "primaryKey")
        _reject_unknown(arguments, {"objectType", "primaryKey"})
        view = self._objects.get_object(project_id, object_type, primary_key, principal)
        return {"object": view.to_dict()}

    def _create_object(
        self,
        project_id: uuid.UUID,
        arguments: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        object_type = _require_string(arguments, "objectType")
        data = arguments.get("data")
        if not isinstance(data, dict):
            raise McpToolFailure(
                "INVALID_ARGUMENTS",
                "data must be an object of property values",
                details=[{"field": "data"}],
            )
        idempotency_key = _require_idempotency_key(arguments)
        _reject_unknown(arguments, {"objectType", "data", "idempotencyKey"})
        view = self._objects.create_object(
            project_id,
            object_type,
            data,
            principal,
            idempotency_key=idempotency_key,
        )
        self._record_data_tool_call(
            project_id,
            principal,
            tool_name="create_object",
            object_type=object_type,
            view=view,
            idempotency_key=idempotency_key,
        )
        return {"objectType": object_type, "object": view.to_dict()}

    def _update_object(
        self,
        project_id: uuid.UUID,
        arguments: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        object_type = _require_string(arguments, "objectType")
        primary_key = _require_string(arguments, "primaryKey")
        data = arguments.get("data")
        if not isinstance(data, dict):
            raise McpToolFailure(
                "INVALID_ARGUMENTS",
                "data must be an object of property values",
                details=[{"field": "data"}],
            )
        expected_revision = arguments.get("expectedRevision")
        if not isinstance(expected_revision, int) or isinstance(expected_revision, bool):
            raise McpToolFailure(
                "INVALID_ARGUMENTS",
                "expectedRevision must be the integer revision returned by get_object",
                details=[{"field": "expectedRevision"}],
            )
        idempotency_key = _require_idempotency_key(arguments)
        _reject_unknown(
            arguments,
            {"objectType", "primaryKey", "data", "expectedRevision", "idempotencyKey"},
        )
        view = self._objects.update_object(
            project_id,
            object_type,
            primary_key,
            data,
            expected_revision,
            principal,
            idempotency_key=idempotency_key,
        )
        self._record_data_tool_call(
            project_id,
            principal,
            tool_name="update_object",
            object_type=object_type,
            view=view,
            idempotency_key=idempotency_key,
        )
        return {"objectType": object_type, "object": view.to_dict()}

    def _semantic_search(
        self,
        project_id: uuid.UUID,
        arguments: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        object_type = _require_string(arguments, "objectType")
        _reject_unknown(arguments, {"objectType", "query", "limit", "minScore", "mode"})
        query = _require_string(arguments, "query")
        limit = _optional_int(arguments, "limit", default=10)
        min_score = arguments.get("minScore", 0.0)
        mode = arguments.get("mode", "hybrid")
        if not isinstance(mode, str) or mode not in {"hybrid", "vector", "bm25"}:
            raise McpToolFailure(
                "INVALID_ARGUMENTS",
                "mode must be hybrid, vector or bm25",
                details=[{"field": "mode"}],
            )
        if isinstance(min_score, bool) or not isinstance(min_score, (int, float)):
            raise McpToolFailure(
                "INVALID_ARGUMENTS",
                "minScore must be a number",
                details=[{"field": "minScore"}],
            )
        result = self._semantic.search(
            project_id,
            object_type,
            query,
            principal,
            limit=limit,
            min_score=float(min_score),
            mode=mode,
        )
        return {
            "objectType": object_type,
            "total": result.total,
            "indexed": result.indexed,
            "provider": result.provider,
            "model": result.model,
            "dimensions": result.dimensions,
            "mode": result.mode,
            "matchedConcepts": [concept.to_dict() for concept in result.matched_concepts],
            "items": [hit.to_dict() for hit in result.items],
        }

    def _ontology_search(
        self,
        project_id: uuid.UUID,
        arguments: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        query = _require_string(arguments, "query")
        _reject_unknown(arguments, {"query", "limit"})
        limit = _optional_int(arguments, "limit", default=10)
        service = KnowledgePageService(self._session)
        items = service.search(project_id, query, principal, limit=limit)
        return {"items": items, "total": len(items)}

    def _ontology_submit_feedback(
        self,
        project_id: uuid.UUID,
        arguments: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        api_name = _require_string(arguments, "apiName")
        useful = arguments.get("useful")
        if not isinstance(useful, bool):
            raise McpToolFailure("INVALID_ARGUMENTS", "useful must be a boolean")
        _reject_unknown(arguments, {"apiName", "useful", "note"})
        note = arguments.get("note")
        if note is not None and not isinstance(note, str):
            raise McpToolFailure("INVALID_ARGUMENTS", "note must be a string")
        return KnowledgePageService(self._session).submit_feedback(
            project_id, api_name, useful, note, principal
        )

    def _ontology_create_page(
        self,
        project_id: uuid.UUID,
        arguments: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        _reject_unknown(
            arguments,
            {"apiName", "displayName", "body", "synonyms", "source", "sourceRefs"},
        )
        api_name = _require_string(arguments, "apiName")
        display_name = _require_string(arguments, "displayName")
        body = _require_string(arguments, "body")
        synonyms = arguments.get("synonyms") or []
        source_refs = arguments.get("sourceRefs") or []
        if not isinstance(synonyms, list) or not isinstance(source_refs, list):
            raise McpToolFailure("INVALID_ARGUMENTS", "synonyms/sourceRefs must be arrays")
        return KnowledgePageService(self._session).create_page(
            project_id,
            api_name=api_name,
            display_name=display_name,
            body=body,
            synonyms=[str(item) for item in synonyms],
            source=str(arguments["source"]) if isinstance(arguments.get("source"), str) else None,
            source_refs=[str(item) for item in source_refs],
            principal=principal,
        )

    def _list_links(
        self,
        project_id: uuid.UUID,
        arguments: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        object_type = _require_string(arguments, "objectType")
        primary_key = _require_string(arguments, "primaryKey")
        _reject_unknown(
            arguments,
            {"objectType", "primaryKey", "linkType", "direction", "limit", "offset"},
        )
        link_type = _optional_string(arguments, "linkType")
        direction = _optional_enum(arguments, "direction", ("outgoing", "incoming"))
        limit = _optional_int(arguments, "limit", default=50)
        offset = _optional_int(arguments, "offset", default=0)

        if link_type is not None:
            rows = self._objects.list_links(
                project_id,
                object_type,
                primary_key,
                link_type,
                principal,
                limit=limit,
                offset=offset,
                direction=direction,
            )
            links = [_link_view(row) for row in rows.links]
            total = rows.total
        else:
            link_types = [
                link
                for link in self._ontology.list_link_types(project_id, principal)
                if object_type in {link.from_type, link.to_type}
            ]
            links = []
            for link in link_types:
                if direction == "outgoing" and link.from_type != object_type:
                    continue
                if direction == "incoming" and link.to_type != object_type:
                    continue
                page = self._objects.list_links(
                    project_id,
                    object_type,
                    primary_key,
                    link.api_name,
                    principal,
                    limit=_MAX_LIMIT,
                    offset=0,
                    direction=direction,
                )
                links.extend(_link_view(row) for row in page.links)
            links.sort(key=lambda item: (item["object"]["title"].lower(), item["linkId"]))
            total = len(links)
            links = links[offset : offset + limit]

        return {
            "objectType": object_type,
            "primaryKey": primary_key,
            "total": total,
            "limit": limit,
            "offset": offset,
            "links": links,
        }

    def _list_actions(
        self,
        project_id: uuid.UUID,
        arguments: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        _reject_arguments(arguments)
        rows = self._ontology.list_action_types(project_id, principal)
        return {"actions": [_action_summary(row) for row in rows]}

    def _describe_action(
        self,
        project_id: uuid.UUID,
        arguments: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        action_type = _require_string(arguments, "actionType")
        _reject_unknown(arguments, {"actionType"})
        contract = self._actions.get_contract(project_id, action_type, principal)
        payload = contract.to_dict()
        payload["mcp"] = _action_mcp_projection(contract.action_config)
        return {"action": payload}

    def _get_action_execution(
        self,
        project_id: uuid.UUID,
        arguments: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        raw_id = _require_string(arguments, "executionId")
        _reject_unknown(arguments, {"executionId"})
        try:
            execution_id = uuid.UUID(raw_id)
        except ValueError as exc:
            raise McpToolFailure(
                "INVALID_ARGUMENTS",
                "executionId must be a UUID",
                details=[{"field": "executionId", "value": raw_id}],
            ) from exc
        execution = self._actions.get_execution(project_id, execution_id, principal)
        return {"execution": execution.to_dict()}

    def _list_audit_events(
        self,
        project_id: uuid.UUID,
        arguments: dict[str, Any],
        principal: Principal,
    ) -> dict[str, Any]:
        object_type = _require_string(arguments, "objectType")
        primary_key = _require_string(arguments, "primaryKey")
        _reject_unknown(arguments, {"objectType", "primaryKey", "limit"})
        limit = _optional_int(arguments, "limit", default=20)
        events = self._objects.list_object_audit(
            project_id,
            object_type,
            primary_key,
            principal,
            limit=limit,
        )
        return {
            "objectType": object_type,
            "primaryKey": primary_key,
            "events": [
                {
                    "id": str(event.id),
                    "eventType": event.event_type,
                    "actorType": event.actor_type,
                    "actorId": str(event.actor_id) if event.actor_id is not None else None,
                    "before": copy.deepcopy(event.before),
                    "after": copy.deepcopy(event.after),
                    "metadata": copy.deepcopy(event.event_metadata),
                    "createdAt": event.created_at.isoformat(),
                }
                for event in events
            ],
        }


class ScopedMcpRuntime:
    """Bind a runtime to one project and principal for a protocol session."""

    def __init__(
        self,
        runtime: McpRuntime,
        project_id: uuid.UUID,
        principal: Principal,
    ) -> None:
        self._runtime = runtime
        self._project_id = project_id
        self._principal = principal

    def list_tools(self) -> list[McpTool]:
        try:
            return self._runtime.list_tools(self._project_id, self._principal)
        except McpToolFailure:
            raise
        except (AuthenticationError, AuthorizationError) as exc:
            raise McpToolFailure(
                getattr(exc, "code", "FORBIDDEN"),
                exc.message,
            ) from exc
        except OntologyServiceError as exc:
            raise McpToolFailure(exc.code, exc.message, details=exc.details) from exc

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        return self._runtime.call_tool(
            self._project_id,
            name,
            arguments,
            self._principal,
        )


# ----------------------------------------------------------------------
# Catalog helpers
# ----------------------------------------------------------------------


def _schema(
    properties: dict[str, Any],
    *,
    required: Sequence[str] = (),
) -> dict[str, Any]:
    schema: dict[str, Any] = {
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
    if required:
        schema["required"] = list(required)
    return schema


def _action_input_schema(parameter_schema: dict[str, Any]) -> dict[str, Any]:
    """Add the MCP-required idempotency key to an action parameter schema."""

    schema = copy.deepcopy(parameter_schema)
    if schema.get("type") != "object":
        schema = {"type": "object", "properties": {}, "additionalProperties": False}
    properties = schema.get("properties")
    if not isinstance(properties, dict):
        properties = {}
        schema["properties"] = properties
    properties["idempotencyKey"] = {
        "type": "string",
        "minLength": 1,
        "maxLength": _MAX_IDEMPOTENCY_KEY_LENGTH,
        "description": (
            "Client-generated key that makes the call replay-safe. Reuse the same "
            "key to retrieve the original execution instead of creating another."
        ),
    }
    schema["additionalProperties"] = False
    required = schema.get("required")
    required = (
        [item for item in required if isinstance(item, str)] if isinstance(required, list) else []
    )
    if "idempotencyKey" not in required:
        required.append("idempotencyKey")
    schema["required"] = required
    return schema


def _properties(config: dict[str, Any]) -> list[dict[str, Any]]:
    raw = config.get("properties")
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def _property_summary(prop: dict[str, Any]) -> dict[str, Any]:
    return {
        "apiName": _string(prop.get("apiName")),
        "displayName": _string(prop.get("displayName")),
        "description": _string(prop.get("description")),
        "dataType": copy.deepcopy(prop.get("dataType")),
        "required": bool(prop.get("required", False)),
        "unique": bool(prop.get("unique", False)),
        "sensitive": bool(prop.get("sensitive", False)),
        "classification": _string(prop.get("classification")),
        "derived": copy.deepcopy(prop.get("derived")),
    }


def _link_summary(link: LinkTypeIndex, object_type: str) -> dict[str, Any]:
    config = link.config_json
    return {
        "apiName": link.api_name,
        "displayName": _string(config.get("displayName")) or link.api_name,
        "description": _string(config.get("description")),
        "fromType": link.from_type,
        "toType": link.to_type,
        "cardinality": link.cardinality,
        "direction": (
            "both"
            if link.from_type == object_type and link.to_type == object_type
            else "outgoing"
            if link.from_type == object_type
            else "incoming"
        ),
        "mcpToolName": _link_mcp_tool(config),
    }


def _action_summary(row: ActionTypeIndex) -> dict[str, Any]:
    config = row.config_json
    governance = config.get("governance")
    governance = governance if isinstance(governance, dict) else {}
    autonomy = governance.get("autonomy")
    autonomy = autonomy if isinstance(autonomy, dict) else {}
    mcp = _action_mcp_projection(config)
    return {
        "actionType": row.api_name,
        "displayName": _string(config.get("displayName")) or row.api_name,
        "description": _string(config.get("description")),
        "targetObjectType": row.target_object_type,
        "riskTier": _string(governance.get("riskTier")),
        "requiresApproval": autonomy.get("requiresHumanApproval") is True,
        "mcp": mcp,
    }


def _action_mcp_projection(config: dict[str, Any]) -> dict[str, Any]:
    projections = config.get("projections")
    projections = projections if isinstance(projections, dict) else {}
    mcp = projections.get("mcp")
    mcp = mcp if isinstance(mcp, dict) else {}
    return {
        "enabled": mcp.get("enabled") is True,
        "toolName": _string(mcp.get("toolName")),
        "description": _string(mcp.get("description")),
        "scopes": [item for item in (mcp.get("scopes") or []) if isinstance(item, str)],
    }


def _object_mcp_tool(config: dict[str, Any]) -> str | None:
    projections = config.get("projections")
    projections = projections if isinstance(projections, dict) else {}
    mcp = projections.get("mcp")
    mcp = mcp if isinstance(mcp, dict) else {}
    if mcp.get("enabled") is not True:
        return None
    return _string(mcp.get("toolName"))


def _link_mcp_tool(config: dict[str, Any]) -> str | None:
    projections = config.get("projections")
    projections = projections if isinstance(projections, dict) else {}
    mcp = projections.get("mcp")
    mcp = mcp if isinstance(mcp, dict) else {}
    if mcp.get("enabled") is not True:
        return None
    return _string(mcp.get("toolName"))


def _link_view(view: Any) -> dict[str, Any]:
    return {
        "linkId": str(view.link_id),
        "linkType": view.link_type,
        "direction": view.direction,
        "object": {
            "id": str(view.object.id),
            "objectType": view.object.object_type,
            "primaryKey": view.object.primary_key,
            "title": view.object.title,
            "revision": view.object.revision,
        },
    }


# ----------------------------------------------------------------------
# Argument validation
# ----------------------------------------------------------------------


def _require_string(arguments: dict[str, Any], field: str) -> str:
    value = arguments.get(field)
    if not isinstance(value, str) or not value.strip():
        raise McpToolFailure(
            "INVALID_ARGUMENTS",
            f"{field} must be a non-empty string",
            details=[{"field": field}],
        )
    return value.strip()


def _require_idempotency_key(arguments: dict[str, Any]) -> str:
    value = arguments.get("idempotencyKey")
    if not isinstance(value, str) or not value.strip():
        raise McpToolFailure(
            "IDEMPOTENCY_KEY_REQUIRED",
            "idempotencyKey is required and must be a non-empty string",
            details=[{"field": "idempotencyKey"}],
        )
    key = value.strip()
    if len(key) > _MAX_IDEMPOTENCY_KEY_LENGTH:
        raise McpToolFailure(
            "INVALID_ARGUMENTS",
            f"idempotencyKey must be at most {_MAX_IDEMPOTENCY_KEY_LENGTH} characters",
            details=[{"field": "idempotencyKey", "maximum": _MAX_IDEMPOTENCY_KEY_LENGTH}],
        )
    return key


def _optional_string(arguments: dict[str, Any], field: str) -> str | None:
    value = arguments.get(field)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise McpToolFailure(
            "INVALID_ARGUMENTS",
            f"{field} must be a non-empty string when provided",
            details=[{"field": field}],
        )
    return value.strip()


def _optional_int(arguments: dict[str, Any], field: str, *, default: int) -> int:
    value = arguments.get(field)
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise McpToolFailure(
            "INVALID_ARGUMENTS",
            f"{field} must be an integer",
            details=[{"field": field}],
        )
    if value < 0:
        raise McpToolFailure(
            "INVALID_ARGUMENTS",
            f"{field} must be zero or greater",
            details=[{"field": field}],
        )
    if field == "limit" and value > _MAX_LIMIT:
        raise McpToolFailure(
            "INVALID_ARGUMENTS",
            f"limit must be at most {_MAX_LIMIT}",
            details=[{"field": field, "maximum": _MAX_LIMIT}],
        )
    return value


def _optional_enum(
    arguments: dict[str, Any],
    field: str,
    allowed: tuple[str, ...],
) -> Literal["outgoing", "incoming"] | None:
    value = arguments.get(field)
    if value is None:
        return None
    if value not in allowed:
        raise McpToolFailure(
            "INVALID_ARGUMENTS",
            f"{field} must be one of: {', '.join(allowed)}",
            details=[{"field": field, "allowed": list(allowed)}],
        )
    return value  # type: ignore[return-value]


def _reject_unknown(arguments: dict[str, Any], allowed: set[str]) -> None:
    unknown = sorted(set(arguments) - allowed)
    if unknown:
        raise McpToolFailure(
            "INVALID_ARGUMENTS",
            f"unknown arguments: {', '.join(unknown)}",
            details=[{"fields": unknown}],
        )


def _reject_arguments(arguments: dict[str, Any]) -> None:
    _reject_unknown(arguments, set())


def _parse_filters(raw: Any) -> list[ObjectFilter]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise McpToolFailure(
            "INVALID_ARGUMENTS",
            "filters must be an array",
            details=[{"field": "filters"}],
        )
    filters: list[ObjectFilter] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise McpToolFailure(
                "INVALID_ARGUMENTS",
                "each filter must be an object",
                details=[{"field": f"filters[{index}]"}],
            )
        prop = item.get("property")
        operator = item.get("operator")
        value = item.get("value")
        if (
            not isinstance(prop, str)
            or not prop.strip()
            or operator not in _FILTER_OPERATORS
            or not isinstance(value, str)
        ):
            raise McpToolFailure(
                "INVALID_ARGUMENTS",
                "filter requires string property, valid operator, and string value",
                details=[{"field": f"filters[{index}]"}],
            )
        filters.append(ObjectFilter(prop.strip(), operator, value))
    return filters


def _parse_sorts(raw: Any) -> list[ObjectSort]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise McpToolFailure(
            "INVALID_ARGUMENTS",
            "sorts must be an array",
            details=[{"field": "sorts"}],
        )
    sorts: list[ObjectSort] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise McpToolFailure(
                "INVALID_ARGUMENTS",
                "each sort must be an object",
                details=[{"field": f"sorts[{index}]"}],
            )
        prop = item.get("property")
        direction = item.get("direction", "asc")
        if not isinstance(prop, str) or not prop.strip() or direction not in _SORT_DIRECTIONS:
            raise McpToolFailure(
                "INVALID_ARGUMENTS",
                "sort requires string property and direction asc or desc",
                details=[{"field": f"sorts[{index}]"}],
            )
        sorts.append(ObjectSort(prop.strip(), direction))
    return sorts


def _string(value: Any) -> str | None:
    return value if isinstance(value, str) else None


_HANDLERS = {
    "list_object_types": McpRuntime._list_object_types,
    "describe_object_type": McpRuntime._describe_object_type,
    "query_objects": McpRuntime._query_objects,
    "get_object": McpRuntime._get_object,
    "create_object": McpRuntime._create_object,
    "update_object": McpRuntime._update_object,
    "semantic_search": McpRuntime._semantic_search,
    "ontology_search": McpRuntime._ontology_search,
    "ontology_submit_feedback": McpRuntime._ontology_submit_feedback,
    "ontology_create_page": McpRuntime._ontology_create_page,
    "list_links": McpRuntime._list_links,
    "list_actions": McpRuntime._list_actions,
    "describe_action": McpRuntime._describe_action,
    "get_action_execution": McpRuntime._get_action_execution,
    "list_audit_events": McpRuntime._list_audit_events,
    "get_ontology_draft": McpRuntime._get_ontology_draft,
    "update_ontology_draft": McpRuntime._update_ontology_draft,
    "validate_ontology_draft": McpRuntime._validate_ontology_draft,
    "diff_ontology_draft": McpRuntime._diff_ontology_draft,
    "submit_publish_proposal": McpRuntime._submit_publish_proposal,
    "list_publish_proposals": McpRuntime._list_publish_proposals,
}
