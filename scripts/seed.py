"""Create the M0 demo tenant and project.

Full demo users, ontology, objects, and actions arrive in later milestones.
"""

from __future__ import annotations

from sqlalchemy import select

from odp_db.models import Project, Tenant
from odp_db.session import SessionLocal


def main() -> None:
    with SessionLocal() as session:
        tenant = session.scalar(select(Tenant).where(Tenant.slug == "acme"))
        if tenant is None:
            tenant = Tenant(slug="acme", name="Acme Retail")
            session.add(tenant)
            session.flush()

        project = session.scalar(
            select(Project).where(
                Project.tenant_id == tenant.id,
                Project.slug == "retail-supply-chain",
            )
        )
        if project is None:
            project = Project(
                tenant_id=tenant.id,
                slug="retail-supply-chain",
                name="Retail Supply Chain",
            )
            session.add(project)

        session.commit()
        print(f"tenant={tenant.slug} project={project.slug} (M0 seed)")


if __name__ == "__main__":
    main()
