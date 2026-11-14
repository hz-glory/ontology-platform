# ODP Core

Ontology Delivery Platform: a multi-tenant SaaS semantic layer that turns one
ontology schema into object storage, generated forms, REST APIs, actions,
approvals, audit events, and agent tools.

The product contract is [`docs/odp-prd.md`](./docs/odp-prd.md). It is the source
of truth for scope, APIs, data model, milestones, and acceptance criteria.
All design documents are indexed in [`docs/README.md`](./docs/README.md).

## Status

**E1–E3 complete and accepted; D1 data binding, D2 integration center, D3 manufacturing pack and demo import, D4 writeback/outbox, D5 runtime v2, D6 AI runtime (MCP tools, RAG, SSE streaming agent), D7 demo applications, D8 demo hardening (one-command reset, 20-minute walkthrough script, failure scenarios, bench baseline, error pages), and D9 authentication/multi-tenancy complete (password auth with verified emails and invitations, per-request role/group resolution, tenant/member/group/project APIs with limits and archive read-only, httpOnly-cookie BFF session, member/group/project settings UI, OIDC login with PKCE and explicit email binding, and a full E4 acceptance suite)** —
repository, local runtime, migrations, health checks, and CI are in place. The
ontology core includes validation, diff, versioned drafts, publish/rollback,
template install, seed data, the REST API, Web pages for objects, links, actions,
KPIs, and versions with rollback, a read-only visual ontology map for business readers,
a YAML draft editor with validate, diff, publish, discard, and revision-conflict
handling, plus a form-based designer for object types, link types, action types,
shared properties, and interfaces. E2-T1 adds persisted object and relationship
instances, manual object entry/update/archive APIs, optimistic revisions,
idempotency, audit, and outbox writes. E2-T2 adds instance-aware publish guards
that block destructive schema changes when object/link instances exist, including
archived objects, and surface the problems as structured validation issues.
E2-T3 adds CSV preview and asynchronous import with insert/upsert, row-level
error reports, cancellation, seven-day file retention, and foreign-key
relationship materialization. E2-T4 adds the Web object data browser with
shareable search/filter/sort/pagination state, generated create/edit forms,
archive and revision-conflict handling, relationship counts, available-action
contracts, and object audit timelines. E2-T5 adds the end-to-end acceptance
suite (concurrent edits, idempotent retries, tenant isolation, archive hiding,
CSV partial success, relationship counts) and verifies the Web flow in a real
browser. E3-T1 adds persisted action executions and approval snapshots,
published-action contracts with JSON Schema generated from parameter and shared
property types, target-object resolution from the single `objectRef` parameter,
execute-permission checks, approval detection, and a write-free `test`/preview
mode with REST contract and preview endpoints. E3-T2 adds action execution via
`POST .../execute` with `Idempotency-Key`, CEL parameter and submission-criteria
validation, ordered declarative rules (`createObject`, `modifyObject`,
`deleteObject`, `createLink`, `deleteLink`), object and action audit events,
atomic business writes, failure rollback with a persisted `failed` execution,
and idempotent replay of the original outcome. E3-T3 adds the approval runtime
(`inbox`, `approve`, `reject`, `cancel`; quorum; row locking; high-risk
self-approval blocking; exactly-once execution) and transactional outbox writes
for every declared side effect with templated idempotency keys. E3-T4 adds the
execution log REST API with filters and pagination, execution detail reads, a
Web action catalog grouped by target object, generated action forms on object
detail pages with preview-before-execute and idempotent submission, and
execution log/detail pages including approval, result, error, and audit IDs.
E3-T5 adds the end-to-end action acceptance suite (preview, idempotency and
conflict, parameter/permission/CEL failures, transactional rollback, outbox
exactly-once writes, approval exactly-once execution, rejection, and execution
log reads), verifies a fresh-database migration round trip and idempotent seed,
and drives the object action form through preview, execute, log filtering, and
detail pages in a real browser. Object forms cover basics, properties, primary/title keys, new object types,
and interface assignment; link forms cover
from/to, cardinality, foreign keys, many-to-many joins, and reference checks;
action forms cover parameters, rules, submission criteria, side effects,
permissions, and governance; shared-property forms cover reusable data types and
reference-safe create/rename/delete; interface forms cover property contracts and
object implementation references. D0 adds the Palantir gap analysis and a
customer-demo route (D1–D8) covering dataset-backed ontology mapping, business
system integration, outbound writeback, query/object-set runtime, an AI tool and
agent layer with MCP, and a manufacturing demo pack. D1 backend adds
PostgreSQL source connections, dataset profiling, object/property/link mappings
with validation and preview, full/incremental object sync with watermarking,
tombstone soft deletes, idempotent upserts, row-level errors, audit, and outbox
writes. D1 UI adds the `/ontology/integrations` workbench: create/test a
PostgreSQL connection, register and profile a dataset, map object properties and
outgoing links with transforms/defaults, validate, preview, run full or
incremental sync, and inspect runs with row-level errors. D2 adds scheduled sync
(manual/hourly/daily) on the shared job queue, single-flight protection, and
retry runs linked to their failed attempt, with worker-side scheduling ticks.
D2 also adds a lineage API and Web page that trace connection → dataset →
object type → action, with mapped object counts, field/link counts, latest run
status, dataset freshness, and a warning panel for object types with no mapping.
D2-T3 adds REST/JSON source connections: base URL, headers, test path, and
timeout configuration; GET dataset reads with `recordsPath`, request params, a
declared or inferred primary key, and an optional watermark query parameter;
profile inference for types/nullability/samples; and full/incremental sync that
reuses the same scheduling, retry, audit, and lineage paths as PostgreSQL.
D2-T4 adds CSV/file source connections with a configured `basePath`, path
traversal protection, delimiter/encoding options, and safe relative dataset
paths; shared tabular profiling now records null counts, distinct/cardinality
counts, sample values, and primary-key suggestions for REST, CSV, and
PostgreSQL datasets; and the workbench displays null rates, cardinality, and
CSV configuration. D3-T1 adds the `discrete-manufacturing` reference pack:
31 object types spanning ERP (customers, sales orders, products, materials, BOM,
inventory, suppliers, purchasing, production orders), MES (work orders,
operations, work centers, machines, downtime, production reports, inspections,
defects, batches, maintenance), CRM (opportunities, service tickets, installed
assets), and HRM (employees, shifts, skills, employee skills, certifications);
48 link types, 12 governed actions, 4 query types, 5 shared property types, and
4 interfaces. The pack validates semantically, installs as a built-in template,
and publishes through the existing ontology service. D3-T2 adds a deterministic
manufacturing source generator: `make demo-data` writes four CSV trees for ERP
(13 tables), MES (10), CRM (4), and HRM (5), plus a `manifest.json` recording
row counts, primary keys, and a walkable trace from `SO-00001` through
production and work orders, machine, batch, inspection, defect, employee,
employee skill, and certification. Output uses a fixed seed and anchor, is
byte-for-byte reproducible, and is covered by count, determinism, foreign-key,
and trace-chain tests. D3-T3 adds a declarative demo mapping
(`schema/examples/discrete-manufacturing.demo-mapping.yaml`) covering 31 tables,
269 properties, and 48 links, plus `make demo-seed`: it creates four CSV
connections, a PostgreSQL `erp-writeback` connection, file datasets, and object
mappings for the `manufacturing-demo` project, creates the ERP
`writeback.erp_production_order_release` table, synchronizes objects in
dependency order, materializes the parent-to-child links, and verifies the full
sales-order-to-employee-qualification trace. Re-running the seed is idempotent
and skips mappings whose last sync succeeded; `--refresh-ontology` republishes
the current template for an existing demo project. `ReleaseProductionOrder`
writes the ontology object, an ERP PostgreSQL upsert row, and a MES `mock://`
webhook through the outbox. Authentication, multi-tenancy, members, groups, and onboarding shipped in D9:
password registration with email verification, invitations and role/group
management whose changes take effect on the next request, per-tenant project
limits and archive read-only semantics, an httpOnly-cookie BFF session for the
web app, and OIDC login. The demo stack still runs `AUTH_MODE=dev`; real
deployments must use `AUTH_MODE=jwt`.

Current implementation status and the next-session handoff are tracked in
[`docs/PROGRESS.md`](./docs/PROGRESS.md).

| Area | Current state |
|---|---|
| Python runtime | FastAPI API, worker loop, MCP tool registry (read tools + action tools) and JSON-RPC runtime |
| Web | Next.js 15 App Router shell, service status page, ontology browser, object data browser with facet chips and generated manual forms, saved object views (save/apply/delete current filters, sorts, and columns), KPI dashboard (targets, progress, OEE breakdown, source links), action catalog and generated action forms with preview/execute, execution log/detail pages with outbox delivery status and replay, visual ontology map, YAML draft editor, version rollback, object/link/action/shared-property/interface form designer, data-integration workbench (PostgreSQL/REST/CSV connections, datasets with null-rate and cardinality metrics, mappings, preview/sync, schedule config, run history), lineage view (connection → dataset → object type → action) |
| Database | PostgreSQL 16, Alembic baseline + `0002_ontology_versions` + `0003_object_instances` + `0004_csv_imports` + `0005_action_executions` + `0006_datasets_and_mappings` + `0007_sync_scheduling` + `0008_dataset_quality` + `0009_outbox_delivery` + `0010_action_compensation` + `0011_outbox_delivery_response` + `0012_query_views` + `0013_object_sets` + `0014_object_search_indexes` + `0015_model_gateway_and_agent` + `0016_semantic_search` + `0017_auth_tenancy` + `0018_oidc_login_codes` |
| Ontology | Validation/diff kernel, draft/publish/rollback service, template install, seed v1, retail and discrete-manufacturing reference packs, ontology browser, visual ontology map, YAML draft editing loop, Web version rollback, full T9 form designer, instance-aware destructive publish guards |
| Objects | Persisted object/link instances, manual create/update/archive, CSV preview/async import, insert/upsert, row-level error reports, cancellation, retention purge, foreign-key relationship materialization, field validation, title recomputation, soft archive, revisions, idempotency, audit, outbox; filters/sorts, ranked property-wide free-text search, scalar-property facets for the current query/filter, object audit timeline, Web data browser and generated forms; saved single-object-type views with filters/sorts/columns, revisioned CRUD, and run endpoint; archived instances still protect published schema; dataset-driven full/incremental sync with watermark, tombstone, idempotent upsert, and row-level errors |
| Integration | PostgreSQL, REST/JSON, and CSV/file connections with redacted credentials and test endpoints, dataset profiling (REST recordsPath, inferred types/PK/samples, null counts, distinct/cardinality counts, CSV delimiter/encoding and base-path safety), object/property/link mapping validation and preview, full/incremental sync with watermark parameters, sync runs and row-level error queries, scheduled/retried sync on the job queue, and live lineage with unmapped-object detection; outbox delivery with event/webhook/postgres adapters, HMAC signing, PostgreSQL insert/update/upsert/CALL writeback with idempotency keys, exponential retry, dead-letter and manual replay |
| Demo data | Deterministic ERP/MES/CRM/HRM CSV trees (32 tables) with fixed seed/anchor, exact counts (2,000 sales orders, 5,000 production orders, 20,000 work orders), manifest primary keys, byte-stable output, cross-source foreign-key checks, and a walkable sales-order-to-certification trace; declarative 31-table/269-property/48-link demo mapping and idempotent `make demo-seed` import (210k objects, 364k links, 5 connections including `erp-writeback`) into the `manufacturing-demo` project |
| API | `/api/v1` ontology draft/version/template/index endpoints, object list/detail/create/update/archive/link/audit endpoints with filters and sorts, object aggregation (count/sum/avg/min/max/group by) and facet endpoints, project KPI list/detail endpoints, saved object-set list/create/get/update/delete/run endpoints with ETag revisions, CSV preview/list/detail/cancel/error-download endpoints, action contract/test/execute endpoints, action execution log/detail, execution outbox events and approval inbox/decision endpoints, query type list/contract/read-only run endpoints, connection/dataset/mapping/preview/sync/sync-run/lineage endpoints, outbox event list/detail/replay endpoints, dev context lookup, ETag revisions, uniform errors, OpenAPI |
| Local stack | Docker Compose + `make dev` |
| Health | `/healthz`, `/readyz`, `/version` on API/MCP; `/healthz` on web |
| CI | Ruff, mypy, pytest, migrations, schema validation, web build, Docker build |

## Requirements

- Python 3.12
- [uv](https://docs.astral.sh/uv/)
- Node.js 22 + npm
- Docker + Docker Compose (for PostgreSQL, MinIO, MailHog)
- `make`

## Quick start

```bash
cp .env.example .env
make install

# PostgreSQL, MinIO, MailHog
make infra

make migrate
make seed
make dev
```

Services:

| Service | URL |
|---|---|
| Web | http://localhost:3000 |
| Demo ontology | http://localhost:3000/w/acme/p/retail-supply-chain/ontology |
| Ontology map | http://localhost:3000/w/acme/p/retail-supply-chain/ontology/map |
| Ontology form designer | http://localhost:3000/w/acme/p/retail-supply-chain/ontology/designer |
| YAML draft editor | http://localhost:3000/w/acme/p/retail-supply-chain/ontology/editor |
| Version history | http://localhost:3000/w/acme/p/retail-supply-chain/ontology/versions |
| API | http://localhost:8000 |
| API docs | http://localhost:8000/docs |
| MCP runtime | http://localhost:8001 |
| MCP discovery | http://localhost:8001/llms.txt |
| MinIO console | http://localhost:9001 |
| MailHog | http://localhost:8025 |

`make dev` starts the four application processes. The web app needs
`apps/web/node_modules`; run `npm --prefix apps/web install` once.

## Manufacturing demo (演示手册入口)

The customer demo is the discrete-manufacturing project: deterministic
ERP/MES/CRM/HRM data synced into one ontology, three AI scenarios, and
reversible failure drills. The 20-minute presenter script lives in
[`docs/demo-walkthrough.md`](./docs/demo-walkthrough.md).

### Local development flow

```bash
make demo-seed        # generate + import the manufacturing demo (~9 min; semantic indexes rebuilt)
make demo-reset       # reset to the clean demo state (~15s with a snapshot; falls back to a full ~9 min rebuild when artifacts/demo-snapshot.dump is absent or stale)
make demo-snapshot    # capture the current state after migrations/generators changed
make demo-rebuild     # full ~9 min rebuild, ignoring any snapshot
make demo-scenarios args=status      # failure-scenario fault report
make agent-eval                      # 6 golden agent conversations (also a demo smoke)
make bench                           # 100k-object performance gate (thresholds enforced)
```

Demo shortcuts for the walkthrough: project URL
`/w/acme/p/manufacturing-demo/control-tower`; failure drills
`make demo-scenarios args=sync-fail|sync-fix|writeback-fail|writeback-fix|approval-reject`.
Reset rebuilds internal tenant/project UUIDs — always reference the project by
slug, never by UUID.

### One-shot Docker demo profile

On a machine with Docker:

```bash
docker compose --profile demo up --build
# demo-seed (one-shot) imports the demo after migrations, including semantic indexes.
```

The profile adds a one-shot `demo-seed` service on top of the platform stack
(`postgres`, `migrate`, `api`, `worker`, `mcp`, `web`). Plain
`docker compose up` keeps the original behavior without demo data. Embeddings
use the offline mock provider by default; set `ODP_EMBEDDING_PROVIDER=openai`
plus `OPENAI_API_KEY` for real vectors. Compose changes are covered by static
tests (`tests/test_docker_demo_profile.py`) because this repo's CI runs Docker
builds as an environment check.

### Rehearsal rules

- Between rehearsals run only `make demo-reset`; no manual SQL.
- End each rehearsal with a reset so every run starts from the same snapshot.
- Health after reset: another `make demo-scenarios args=status` shows both
  faults inactive, no dead outbox events, and all recent sync runs succeeded.

### MCP

The MCP service exposes a stateless JSON-RPC endpoint at `POST /mcp`. In
development, pass the project id in `X-Project-Id` (or set
`MCP_DEFAULT_PROJECT_ID`) and keep `AUTH_MODE=dev`:

```bash
curl -s http://localhost:8001/mcp \
  -H 'Content-Type: application/json' \
  -H 'X-Project-Id: <project-id>' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call",
       "params":{"name":"query_objects",
                 "arguments":{"objectType":"WorkOrder","limit":5}}}'
```

`GET /llms.txt` lists the transport and tools; the API also serves
`GET /api/v1/projects/{project_id}/mcp/tools` for discovery.

Published actions with `projections.mcp.enabled: true` become write tools under
their `toolName`. Every action call requires `idempotencyKey`; reusing the key
returns the original execution. Actions that require human approval return
`proposal: true` with `pending_approval`, and an approver completes them through
the existing approval API:

```bash
curl -s http://localhost:8001/mcp \
  -H 'Content-Type: application/json' \
  -H 'X-Project-Id: <project-id>' \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call",
       "params":{"name":"approve_refund",
                 "arguments":{"refund":{"primaryKey":"RF-1"},
                              "approvedAmount":{"amount":"50.00","currency":"CNY"},
                              "reason":"approved by finance",
                              "idempotencyKey":"demo-refund-1"}}}'
```

Action tool calls write an `mcp.tool_called` audit event.

### Run everything in Docker

```bash
docker compose up --build
```

The `migrate` service runs `alembic upgrade head` before API, worker, and MCP
start.

## Common commands

```bash
make help          # list targets
make test          # pytest
make lint          # ruff + mypy
make schema        # validate ontology examples
make check         # lint + test + schema
make smoke         # curl health endpoints
make migrate          # apply migrations
make migrate-down     # roll back
make migration-check  # fail on model/migration drift
make revision m="add auth tables"
make seed          # demo tenant/project + published ontology v1
make demo-data     # deterministic ERP/MES/CRM/HRM demo CSV sources
make demo-seed     # generate sources and import the manufacturing demo project
make bench         # 100k-object list/aggregate/search/facet baseline
```

Web checks:

```bash
make web-install
make web-check
```

## Repository layout

```text
apps/
  api/             FastAPI application
  worker/          PostgreSQL-backed job loop
  mcp/             MCP service (JSON-RPC runtime, discovery, stdio-free HTTP)
  web/             Next.js application
packages/
  core/            IDs, settings, logging, ontology validation/diff kernel
  db/              SQLAlchemy models, session, Alembic migrations
schema/            Ontology JSON Schemas and reference packs
scripts/           Dev, seed, and smoke helpers
infra/docker/      Shared Python image
docs/              PRD, design notes, ADRs, progress
docs/manual/       Customer usage manual with screenshots (docs/manual/README.md)
tests/             Unit/API tests
```

## Current boundaries

Implemented:

- UUIDv7 identifiers.
- Environment-backed settings and structured JSON logs.
- Tenant/project/job queue tables.
- Ontology version, published query index, and append-only audit tables.
- Worker queue claim/fail/retry loop with `import_csv`, `materialize_links`, and `purge_expired` handlers.
- Health and readiness endpoints.
- Next.js shell with live API health, ontology pages, a read-only visual ontology map, a YAML draft editor, version rollback, and object/link/action/shared-property/interface form designers.
- Visual ontology map: published object types as nodes, link types as directed edges, search and highlight, zoom/pan, and detail panels for object properties, interfaces, related actions, and relationship mappings.
- Draft save, validate, diff, publish, discard, Web rollback from published versions, and `If-Match` revision-conflict handling.
- Object type form editing: basics, properties, primary/title keys, new object types, interface assignment, save, publish, reload, reset, and conflict recovery.
- Link type form editing: from/to, cardinality, foreign keys, many-to-many joins, new/delete relationships, and inline object/property reference checks.
- Action type form editing: parameters, rules, submission criteria, side effects, permissions, governance, new action creation, and inline reference checks.
- Shared property form editing: reusable data types, enum/object/shared references, new/delete, and reference-safe rename/delete of unsaved resources.
- Interface form editing: property contracts, new/delete, object implementer references, and inline data-type checks.
- Object instance persistence with tenant/project scoping, active-primary-key uniqueness, soft archive, and optimistic `revision`.
- Manual object entry through `system:create/update/archive:<ObjectType>` semantics: field validation from published schema, title recomputation, unique-property checks, `If-Match`, `Idempotency-Key`, audit, outbox, and idempotent retry.
- Object list/search/pagination, object detail, and outgoing/incoming relationship reads by link type.
- Object data Web browser: title key plus up to five configurable columns, property-wide fuzzy search over title, primary key, and text properties, typed filters (`eq/neq/in/contains/gt/lt`, max five), sorting (max two), scalar-property facet chips for enum/boolean fields (up to three facets, top five values) that apply `property:eq:value`, pagination, empty states, and shareable URL state.
- Saved object views: project-scoped, single-object-type definitions (query, filters, sorts, columns) with optimistic revisions, CRUD/run API, and Web save/apply/delete controls.
- Object search acceptance suite (`tests/test_object_search_pg.py`): property-only matches, case-insensitive/enum matches, relevance ordering, explicit-sort override, numeric exclusion, wildcard escaping, archive exclusion, and project isolation.
- Object facet acceptance suites (`tests/test_object_facets_pg.py`, `tests/test_api_object_facets.py`): filtered/searched counts, null omission, deterministic ordering/limits, archive/project isolation, and rejection of derived, sensitive, complex, unknown, and duplicate facets.
- Project KPI catalog: five manufacturing metrics (OTIF proxy, OEE proxy, defect rate, inventory availability, supplier fill rate) with targets, direction, formula, source object types, numerator/denominator, sample size, availability/no-data reasons, and OEE component breakdown; read-only project-scoped SQL over non-archived objects.
- KPI Web page: metric cards with target progress, on/off-target status, OEE breakdown chips, formula/source table, and links into source object data.
- KPI acceptance suites (`tests/test_kpi_service_pg.py`, `tests/test_api_kpis.py`): catalog values, breakdown, unknown KPI, unpublished ontology, archive/project isolation, no-data handling, API forwarding, and OpenAPI.
- D5 performance baseline (`make bench`, `scripts/benchmark_d5.py`): deterministic 100,000-object project, 30-run p50/p95/max timings, list p95 < 300 ms and aggregate p95 < 1 s gates, plus filtered/deep-page list, search, and facet timings; disposable tenant is removed automatically. `tests/test_benchmark_helpers.py` covers percentile math, deterministic records, batch bounds, and threshold evaluation.
- D6 MCP runtime (`packages/db/odp_db/mcp_runtime.py`, `apps/mcp/odp_mcp/protocol.py`): nine ontology-derived read tools for object types, queries, object detail, links, action contracts, action executions, and audit; one write tool per enabled action projection with required `idempotencyKey`, replay-safe execution, approval proposals, and `mcp.tool_called` audit; stateless JSON-RPC `POST /mcp` with `initialize`/`ping`/`tools/list`/`tools/call`, batch/notification support, structured tool errors, `X-Project-Id` development scope, `GET /llms.txt`, and `GET /api/v1/projects/{id}/mcp/tools` discovery.
- Object detail Web page: grouped properties, outgoing/incoming links grouped by link type with counts, available action contracts, object audit timeline, edit and archive entry points.
- Generated object create/edit forms from the published schema: `projections.form=false` fields hidden, complex types edited as JSON, high/critical object types hide Web write entry points, and writes use system data-entry actions with `Idempotency-Key`/`If-Match`.
- E2 acceptance suite (`tests/test_e2_acceptance_pg.py`): concurrent edit winner/loser, idempotent retry and payload conflict, tenant isolation, archive hiding, CSV partial success with error report, relationship direction/counts, and filter/sort.
- CSV import: multipart upload, ten-row preview with inferred mapping, insert/upsert, per-row validation errors with line/row/column/raw value, partial success, cancellation, downloadable error CSV, seven-day retention purge, and idempotent foreign-key link materialization.
- Dev-only tenant/project context lookup for the no-login Web pages.
- CI and local/docker run paths.

Deliberately not implemented yet:

- API keys/scopes for machine callers and a public REST OpenAPI surface (user
  auth is live: password sessions, invitations, groups, OIDC; see D9).
- Outbox worker delivery/query APIs (P1; writes are already transactional).
- S3/MinIO-backed import storage adapter; the service uses a local filesystem adapter behind the same interface.
- MCP builder profile, API keys/scopes, model gateway, Agent, RAG, and evaluation (next D6 tasks).

## Security notes

- `.env` is git-ignored. `.env.example` contains local-only defaults.
- Never commit real tokens, database passwords, or encryption keys.
- API docs are disabled when `APP_ENV=production`.
- The current Docker Compose file is for local development, not production.
- `AUTH_MODE=dev` is an explicit local-only switch. Development scripts set it;
  production startup rejects it. Authentication is still deferred, so do not
  expose the API or Web app publicly until the auth/tenancy milestone is complete.

## Next milestone

E1–E5 and the demo track are complete: D1–D5 (data binding, integration center,
manufacturing pack/import, writeback/outbox, runtime v2), D6 (AI runtime:
deterministic model gateway, MCP tool projection with approval proposals, RAG
indexing, sampled guardrails, golden agent evaluations, SSE streaming), D7 demo
applications (control tower, order 360 with Copilot, quality workbench,
supply-risk board), and D8 demo hardening (snapshot reset in seconds, the
20-minute walkthrough with reversible sync-fail / writeback-fail / approval
reject drills, the passing benchmark gate, and project-level error/404 pages),
and authentication/multi-tenancy shipped in D9; no real customer deployment
may run `AUTH_MODE=dev`.

E1–E3 are complete and accepted; D1 is complete (backend plus the Web
integration workbench) and D2 is complete with scheduled sync, retry, lineage,
PostgreSQL/REST/CSV connectors, and dataset quality metrics. D3-T1 delivered the
manufacturing pack, D3-T2 delivered its deterministic four-source data set, and
D3-T3 delivered the declarative mapping, one-click import, and `make demo-seed`.
D4-T1/T2 delivered outbox delivery with retry, DLQ, and execution-detail replay;
D4-T3 added the PostgreSQL writeback adapter and action writeback bindings, so
`ReleaseProductionOrder` now updates the ontology, writes the ERP table, and calls
the MES mock webhook without duplicate rows on retry. D4-T4 made
`governance.compensation` executable: compensation is a normal action execution
with parameter seeding, manual-reason enforcement, an ISO-8601 window, audit
links, and an execution-detail panel. D4-T5 persists each delivery response
(HTTP status/body, PostgreSQL row count, duration) and shows external
acknowledgements in the execution detail. D5-T1 adds the read-only Query Type
runtime: inline SQL in the pack contract, project-scoped query views, a shared
SQL allowlist (single SELECT/WITH, no writes, declared bind parameters, no
server-side file/OS functions), read-only transactions with statement timeouts
and row limits, struct/object-set output projection, and list/contract/run API
endpoints. D5-T2 adds object aggregation: count/sum/avg/min/max metrics,
single- or multi-property grouping, the existing object filter language, grouped
pagination, and a JSON-safe aggregate API. D5-T3 adds read-time CEL derived
properties: declaration-order chaining, publish-time expression/reference and
write-boundary validation, read-time evaluation merged into object responses,
and clear rejection of derived properties in filters, sorts, groups, metrics,
and writes. D5-T4 adds project-scoped saved object sets: revisioned CRUD for a
single object type, definition validation against the published ontology,
list filters by object type, a run endpoint that reuses the object runtime, and
a Web panel to save, apply, and delete current list views. D5-T5 adds ranked
property-wide search: case-insensitive matching across title, primary key, and
persisted text-like properties, wildcard escaping, relevance ordering (exact →
prefix → contains → property-only) when no explicit sort is supplied, and a
trigram index for primary keys. D5-T6 adds scalar-property facets: value counts
for up to three properties, computed against the same query/filters as the
object list, with null buckets omitted and deterministic count/value ordering;
the Web list page renders enum/boolean facets as one-click `property:eq:value`
filter links. D5-T7 adds a read-only KPI catalog: five manufacturing metrics
(order on-time delivery, OEE, defect rate, inventory availability, and supplier
fill rate) computed with project-scoped SQL over object data, plus
availability/no-data handling and a Web KPI page with targets, progress, OEE
breakdown, and source-object links. D5-T8 adds `make bench`, a deterministic
100,000-object baseline that gates the object list (p95 < 300 ms) and grouped
aggregation (p95 < 1 s) while reporting filtered/deep-page list, search, and
facet timings. D6-T1 adds the read-only MCP runtime: a registry derived from the
published ontology (object types, object queries, links, action contracts,
executions, and audit), a stateless JSON-RPC `POST /mcp` endpoint
(`initialize`/`ping`/`tools/list`/`tools/call`), `X-Project-Id` development
project scope, `llms.txt`, and an API discovery endpoint for the same tools.
D6-T2 adds action MCP tools: enabled `projections.mcp` actions become write
tools with a required idempotency key, reuse the existing action runtime for
validation/approval/rules/writeback/outbox, return `proposal: true` for actions
awaiting human approval, and write `mcp.tool_called` audit events.
D5 is complete; D6/D7/D8 are complete as of the Status section. The demo track
shipped: a repeatable 20-minute customer demo with a one-command reset; the goal
was reached at D8; D9 authentication/multi-tenancy is complete as well.

The gap analysis, two build tracks (ontology configuration and business-system
integration), manufacturing case, and 20-minute demo script are in
[`docs/palantir-gap-and-demo-roadmap.md`](./docs/palantir-gap-and-demo-roadmap.md).

Docker image builds remain a CI/environment check because this machine has no
Docker CLI/daemon (compose config correctness is covered by static tests in
`tests/test_docker_demo_profile.py`). Authentication remains a release gate and
must be completed before any real customer deployment. See `docs/PROGRESS.md`
for the current order.
