# ADR 0001: M0 runtime layout

- Status: accepted
- Date: 2026-10-25
- Owners: platform

## Context

The PRD describes a modular monolith with four processes (`api`, `worker`,
`mcp`, `web`) and shared Python packages. M0 only needs a runnable skeleton,
one migration, local orchestration, and health checks. We need a layout that
does not force premature service splits but keeps process boundaries explicit.

## Decision

1. Use one Python distribution (`odp-core`) containing `odp_core`, `odp_db`,
   `odp_api`, `odp_worker`, and `odp_mcp`. Each process imports shared services
   instead of duplicating business logic. A future split is possible without
   changing the API contract.
2. Keep the web app as a separate npm package under `apps/web`.
3. Use a root `docker-compose.yml` for the local stack. The PRD's `make dev`
   path runs processes directly; `docker compose up` is the reproducible path.
4. Run Alembic from `packages/db/alembic.ini` against the same
   `DATABASE_URL` as the application.
5. Generate UUIDv7 in application code so every table uses time-ordered IDs
   without a PostgreSQL extension.
6. M0 MCP is a health-checked HTTP shell. `POST /mcp` returns
   `501 MCP_NOT_IMPLEMENTED`; typed tools arrive in M6.

## Consequences

- Local development is fast: one editable Python environment, one web package.
- Docker images share one Python image and differ only by command.
- Package boundaries are enforced by convention and imports, not separate
  releases.
- M0 does not claim MCP protocol compatibility. Clients see an explicit 501
  instead of a misleading partial implementation.
- The baseline migration contains only `tenants`, `projects`, and `job_queue`.
  Auth and ontology tables are added in later milestones.

## Alternatives considered

- **Separate Python distributions per process**: rejected for M0 because it
  adds packaging overhead without a current deployment need.
- **Microservices**: rejected; contradicts the PRD's modular monolith decision.
- **Database-generated UUIDs**: rejected; UUIDv7 is not available in PostgreSQL
  16 by default, and application-generated IDs make tests deterministic.
- **Fake MCP implementation**: rejected; returning 501 is safer than exposing
  an incomplete protocol surface.
