from __future__ import annotations

from sqlalchemy.orm import configure_mappers

from odp_db.base import Base
from odp_db.models import JobQueue, Project, Tenant


def test_m0_tables_are_registered() -> None:
    assert {"tenants", "projects", "job_queue"} <= set(Base.metadata.tables)


def test_mappers_configure() -> None:
    configure_mappers()

    assert Tenant.projects.property.mapper.class_ is Project
    assert Project.tenant.property.mapper.class_ is Tenant
    assert JobQueue.__tablename__ == "job_queue"
