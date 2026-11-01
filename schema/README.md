# ODP Ontology Schema (v0.1 draft)

This directory contains the first executable draft of the ODP L0 ontology contract.

Product scope, MVP boundaries, API/MCP contracts, and deployment plan are in [`../docs/odp-prd.md`](../docs/odp-prd.md).

## Files

| File | Purpose |
|---|---|
| `odp-ontology-pack.schema.json` | JSON Schema for `kind: OntologyPack` (L1/L2/L3 full definitions) |
| `odp-ontology-overlay.schema.json` | JSON Schema for `kind: OntologyOverlay` (L2/L3 semantic patches) |
| `examples/retail-supply-chain.pack.yaml` | Reference L1 pack: Order, Supplier, SKU, Shipment, Refund, RefundDecision |
| `examples/acme-retail.overlay.yaml` | L2 tenant overlay: risk score, compliance tier, CFO approval, notification |
| `examples/discrete-manufacturing.pack.yaml` | Manufacturing L1 pack: 31 ERP/MES/CRM/HRM object types, 48 links, 12 actions, 4 queries, 5 shared types, 4 interfaces |

## Validate

```bash
cd ..
uv sync --extra dev
uv run python schema/validate.py
# OK
#   objects=6 links=6 actions=5 queries=1 shared=2 interfaces=1
#   pack=retail-supply-chain.pack.yaml overlay=acme-retail.overlay.yaml

uv run python schema/validate.py schema/examples/discrete-manufacturing.pack.yaml --no-overlay
# OK
#   objects=31 links=48 actions=12 queries=4 shared=5 interfaces=4
#   pack=discrete-manufacturing.pack.yaml overlay=none
```

Both packs are also built-in templates, so they can be installed from the API
(`POST /api/v1/projects/{project_id}/ontology/install-template` with
`{"template": "discrete-manufacturing"}`) or the Web template picker.

`validate.py` is a thin CLI over `odp_core.ontology`. It runs JSON Schema validation
plus semantic checks:

- unique `apiName` within each collection
- primary/title key exists
- link endpoints and FK/join properties exist
- action parameter object references exist
- rule object/link references exist
- MCP tool names are unique
- REST paths are unique
- every action has a non-empty `permissions.execute`
- high/critical actions have `audit.enabled`
- overlay targets and paths resolve

Current status: retail pack + overlay and the manufacturing pack pass (2026-11-01).
Manufacturing semantic checks additionally assert 31 object types, 48 link types,
12 action types, 4 query types, 5 shared property types, and 4 interfaces in
`tests/test_ontology_templates.py`.

## Core decisions

### Pack vs overlay

- **OntologyPack** is a complete model. L1 reference packs are complete by definition; a tenant can also ship a self-contained pack.
- **OntologyOverlay** is a patch set. It targets a base pack by `pack + version range` and applies semantic patches.
- Overlay is not a fork: the base pack remains the source of truth.

### Target selectors

Overlay patches use:

```yaml
target:
  kind: ObjectType | LinkType | ActionType | Interface | SharedPropertyType | QueryType
  apiName: Order
  path: properties          # optional; dot path inside the resource
```

This is deliberately **not** JSON Pointer. Stable `apiName` selectors survive internal refactors.

### Patch semantics

- `add` with `path`: append to an array (e.g. add a property, a criterion, a side effect).
- `add` without `path`: create a new resource (e.g. add an action).
- `replace`: replace the value at `path`.
- `remove`: remove an optional extension. Semantic lint must reject removal of L1 required fields.

### L1 actions are reference contracts

The L1 pack may define action shapes (parameters, rule types, side-effect types), but the roles, thresholds, and approval chains in the example are placeholders. A tenant overlay must bind them before production use. This keeps L1 at the "grammar" level and L2 at the "policy" level.

### Action target convention (MVP)

The schema keeps actions object-agnostic. For the MVP runtime, an ActionType has **at most one** parameter with `dataType.type: objectRef` and `multiple: false`; that parameter is the action target. REST/MCP resolve the target from this parameter. Actions without an `objectRef` parameter are global actions. Multi-object actions are P1.

The MCP tool name defaults to `snake_case(apiName)` and can be overridden by `projections.mcp.toolName`. The REST execute endpoint is `POST /api/v1/projects/{project_id}/actions/{apiName}/execute`.

### System data-entry actions (MVP runtime)

The pack schema deliberately does not contain CRUD actions. At runtime, for each `active` ObjectType, the platform generates three system actions:

| Action | Purpose | Default permission |
|---|---|---|
| `system:create:<ObjectType>` | Create one object from a generated form | `operator+` (high/critical: `builder+`) |
| `system:update:<ObjectType>` | Update form-visible properties | `operator+` (high/critical: `builder+`) |
| `system:archive:<ObjectType>` | Soft-delete an object | `owner` / `admin` |

`operator+` means owner/admin/builder/operator. These actions are not written into `actionTypes`, cannot be edited or deleted, and are **not exposed via MCP**. They reuse the normal action runtime for validation, permission, transaction, audit, outbox, and idempotency. The Web form is generated from the published schema; CSV import remains a separate asynchronous job.

REST endpoints:

```text
POST   /projects/{project_id}/objects/{object_type}
PATCH  /projects/{project_id}/objects/{object_type}/{primary_key}
DELETE /projects/{project_id}/objects/{object_type}/{primary_key}
```

Create, update, and archive require `Idempotency-Key`. Update and archive require `If-Match` with the object `revision`; a mismatch returns `409 VERSION_CONFLICT`. These endpoints require a human user JWT, not an API Key; API Key calls return `403 HUMAN_SESSION_REQUIRED`.

Manual entry uses properties whose `projections.form` is not `false` (absent means `true`). Properties with `form: false` are hidden from generated forms and rejected by the data-entry endpoints. A required property with `form: false` must have a valid `default`; otherwise publishing must fail. Object types with `governance.riskTier` of `high` or `critical` require `builder+` for manual create/update; otherwise `operator+` is sufficient. Manual entry is a data-maintenance path and does not replace business actions.

### Governance is an ODP extension

`governance` is not a Palantir primitive. It is included in the draft because the action contract is incomplete without:

- risk tier
- autonomy ceiling
- human approval
- reversibility and compensation
- budget / timeout

It can be split into a separate `ActionPolicy` schema later without changing the core object/link/action grammar.

### Expressions

The draft uses a small expression convention:

- `$refund` — parameter reference
- `$refund.refundId` — object property
- `$now` — action start time
- `$uuid` — action-scoped UUID (stable within one execution)
- `$action.id` — execution ID, stable across retries
- `$user.id` / `$user.groups` — current principal

The runtime must compile these to CEL/OPA/Temporal according to the rule type. The schema only validates that the expression is a string.

## Semantic checks not covered by JSON Schema

JSON Schema validates shape. A separate `odp validate` command must check:

- unique `apiName` within each collection
- `primaryKey` and `titleKey` exist on the object type
- required properties and the primary key, when hidden from generated forms (`projections.form: false`), have a `default`
- link endpoints and FK/join properties exist
- action parameter object references exist
- rule object/link references exist
- MCP tool names are globally unique
- REST paths do not collide
- L2 overlay cannot remove L1 required fields or change primary/title keys
- high-risk actions have `governance`, `permissions.execute`, and `audit.enabled`
- overlay `value` payloads are validated against the corresponding resource schema (e.g. a new ActionType must satisfy the ActionType definition)

## Next draft increments

1. Add `ProcessPack` (L3) for Temporal workflow bindings.
2. Add `policy` references so OPA Rego files can be versioned with the pack.
3. Add a `change plan` schema (`plan → blast radius → apply → proof`).
4. Add a TypeScript type generator and a Go/Python runtime validator.
5. Add a compatibility test: generate MCP tool + REST route from the same ActionType and assert input schemas match.
