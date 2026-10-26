"""Create the demo tenant/project and publish the retail ontology v1.

The seed is idempotent and is also exercised twice by CI.
"""

from __future__ import annotations

from odp_db.seed import seed_demo
from odp_db.session import SessionLocal


def main() -> None:
    with SessionLocal() as session:
        result = seed_demo(session)

    status = "published" if result.created_ontology else "already published"
    print(
        f"tenant={result.tenant_slug} project={result.project_slug} "
        f"ontology=v{result.ontology_version} ({status})"
    )
    for warning in result.template_warnings:
        print(f"warning: {warning.code}: {warning.message}")


if __name__ == "__main__":
    main()
