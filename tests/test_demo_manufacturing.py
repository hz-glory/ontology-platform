"""D3 manufacturing demo data acceptance tests.

The generator is pure Python and writes CSV files only, so these tests run
without PostgreSQL. They pin the demo contract: exact row counts, byte-stable
output, referential integrity across the four simulated sources, and the
sales-order-to-qualification trace recorded in the manifest.
"""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import pytest

from odp_db.demo_manufacturing import DemoDataManifest, generate_manufacturing_demo

EXPECTED_TABLES: dict[str, dict[str, int]] = {
    "erp": {
        "customer": 300,
        "supplier": 40,
        "material": 300,
        "product": 50,
        "bill_of_material": 50,
        "bom_component": 218,
        "warehouse": 6,
        "inventory_balance": 1800,
        "purchase_order": 800,
        "purchase_order_line": 1650,
        "sales_order": 2000,
        "sales_order_line": 3983,
        "production_order": 5000,
    },
    "mes": {
        "work_center": 15,
        "machine": 50,
        "work_order": 20000,
        "operation": 80000,
        "production_report": 40000,
        "downtime_event": 4000,
        "batch": 20000,
        "quality_inspection": 20000,
        "defect": 5983,
        "maintenance_order": 600,
    },
    "crm": {
        "customer": 300,
        "opportunity": 400,
        "installed_asset": 500,
        "service_ticket": 1200,
    },
    "hrm": {
        "skill": 20,
        "employee": 300,
        "shift": 9,
        "employee_skill": 900,
        "certification": 300,
    },
}


@pytest.fixture(scope="module")
def manifest(tmp_path_factory: pytest.TempPathFactory) -> DemoDataManifest:
    output = tmp_path_factory.mktemp("manufacturing-demo")
    return generate_manufacturing_demo(output)


def _rows(manifest: DemoDataManifest, source: str, table: str) -> list[dict[str, str]]:
    table_info = manifest.table(source, table)
    path = manifest.output_dir / source / table_info.file
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _ids(rows: list[dict[str, str]], column: str) -> set[str]:
    return {row[column] for row in rows}


def _file_hashes(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _assert_foreign_keys(
    rows: list[dict[str, str]],
    column: str,
    targets: set[str],
    *,
    label: str,
) -> None:
    missing = sorted({row[column] for row in rows} - targets)
    assert not missing, f"{label}.{column} references missing rows: {missing[:5]}"


def test_manifest_counts_and_shape(manifest: DemoDataManifest) -> None:
    payload = manifest.to_dict()

    assert payload["apiVersion"] == "odp.demo/v1alpha1"
    assert payload["kind"] == "DemoDataManifest"
    assert payload["seed"] == 20261101
    assert payload["anchor"] == "2025-11-01T00:00:00Z"
    assert payload["windowEnd"] == "2026-10-31T23:59:59Z"

    assert [source["name"] for source in payload["sources"]] == [
        "erp",
        "mes",
        "crm",
        "hrm",
    ]

    for source in payload["sources"]:
        expected = EXPECTED_TABLES[source["name"]]
        assert [table["name"] for table in source["tables"]] == list(expected)
        assert {table["name"]: table["rows"] for table in source["tables"]} == expected


def test_manifest_file_matches_returned_manifest(manifest: DemoDataManifest) -> None:
    path = manifest.output_dir / "manifest.json"
    assert path.read_text(encoding="utf-8") == (
        json.dumps(
            manifest.to_dict(),
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n"
    )


def test_generation_is_byte_for_byte_deterministic(
    manifest: DemoDataManifest,
    tmp_path: Path,
) -> None:
    second = generate_manufacturing_demo(tmp_path / "second")

    assert _file_hashes(manifest.output_dir) == _file_hashes(second.output_dir)


def test_erp_referential_integrity(manifest: DemoDataManifest) -> None:
    customers = _ids(_rows(manifest, "erp", "customer"), "customer_id")
    suppliers = _ids(_rows(manifest, "erp", "supplier"), "supplier_id")
    materials = _ids(_rows(manifest, "erp", "material"), "material_id")
    products = _ids(_rows(manifest, "erp", "product"), "product_id")
    boms = _ids(_rows(manifest, "erp", "bill_of_material"), "bom_id")
    warehouses = _ids(_rows(manifest, "erp", "warehouse"), "warehouse_id")
    purchase_orders = _ids(_rows(manifest, "erp", "purchase_order"), "purchase_order_id")
    sales_orders = _ids(_rows(manifest, "erp", "sales_order"), "sales_order_id")
    production_orders = _ids(_rows(manifest, "erp", "production_order"), "production_order_id")
    employees = _ids(_rows(manifest, "hrm", "employee"), "employee_id")

    products_rows = _rows(manifest, "erp", "product")
    _assert_foreign_keys(products_rows, "material_id", materials, label="product")

    _assert_foreign_keys(
        _rows(manifest, "erp", "bom_component"),
        "bom_id",
        boms,
        label="bom_component",
    )
    _assert_foreign_keys(
        _rows(manifest, "erp", "bom_component"),
        "material_id",
        materials,
        label="bom_component",
    )
    _assert_foreign_keys(
        _rows(manifest, "erp", "inventory_balance"),
        "material_id",
        materials,
        label="inventory_balance",
    )
    _assert_foreign_keys(
        _rows(manifest, "erp", "inventory_balance"),
        "warehouse_id",
        warehouses,
        label="inventory_balance",
    )
    _assert_foreign_keys(
        _rows(manifest, "erp", "purchase_order"),
        "supplier_id",
        suppliers,
        label="purchase_order",
    )
    _assert_foreign_keys(
        _rows(manifest, "erp", "purchase_order"),
        "buyer_id",
        employees,
        label="purchase_order",
    )
    _assert_foreign_keys(
        _rows(manifest, "erp", "purchase_order_line"),
        "purchase_order_id",
        purchase_orders,
        label="purchase_order_line",
    )
    _assert_foreign_keys(
        _rows(manifest, "erp", "purchase_order_line"),
        "material_id",
        materials,
        label="purchase_order_line",
    )
    _assert_foreign_keys(
        _rows(manifest, "erp", "sales_order"),
        "customer_id",
        customers,
        label="sales_order",
    )
    _assert_foreign_keys(
        _rows(manifest, "erp", "sales_order"),
        "sales_rep_id",
        employees,
        label="sales_order",
    )
    _assert_foreign_keys(
        _rows(manifest, "erp", "sales_order_line"),
        "sales_order_id",
        sales_orders,
        label="sales_order_line",
    )
    _assert_foreign_keys(
        _rows(manifest, "erp", "sales_order_line"),
        "product_id",
        products,
        label="sales_order_line",
    )
    _assert_foreign_keys(
        _rows(manifest, "erp", "production_order"),
        "product_id",
        products,
        label="production_order",
    )
    _assert_foreign_keys(
        _rows(manifest, "erp", "production_order"),
        "sales_order_id",
        sales_orders,
        label="production_order",
    )
    assert production_orders


def test_mes_referential_integrity(manifest: DemoDataManifest) -> None:
    employees = _ids(_rows(manifest, "hrm", "employee"), "employee_id")
    materials = _ids(_rows(manifest, "erp", "material"), "material_id")
    production_orders = _ids(_rows(manifest, "erp", "production_order"), "production_order_id")
    work_centers = _ids(_rows(manifest, "mes", "work_center"), "work_center_id")
    machines = _ids(_rows(manifest, "mes", "machine"), "machine_id")
    work_orders = _ids(_rows(manifest, "mes", "work_order"), "work_order_id")
    batches = _ids(_rows(manifest, "mes", "batch"), "batch_id")
    inspections = _ids(
        _rows(manifest, "mes", "quality_inspection"),
        "quality_inspection_id",
    )

    _assert_foreign_keys(
        _rows(manifest, "mes", "work_center"),
        "supervisor_id",
        employees,
        label="work_center",
    )
    _assert_foreign_keys(
        _rows(manifest, "mes", "machine"),
        "work_center_id",
        work_centers,
        label="machine",
    )
    _assert_foreign_keys(
        _rows(manifest, "mes", "work_order"),
        "production_order_id",
        production_orders,
        label="work_order",
    )
    _assert_foreign_keys(
        _rows(manifest, "mes", "work_order"),
        "work_center_id",
        work_centers,
        label="work_order",
    )
    _assert_foreign_keys(
        _rows(manifest, "mes", "operation"),
        "work_order_id",
        work_orders,
        label="operation",
    )
    _assert_foreign_keys(
        _rows(manifest, "mes", "operation"),
        "work_center_id",
        work_centers,
        label="operation",
    )
    _assert_foreign_keys(
        _rows(manifest, "mes", "production_report"),
        "work_order_id",
        work_orders,
        label="production_report",
    )
    _assert_foreign_keys(
        _rows(manifest, "mes", "production_report"),
        "machine_id",
        machines,
        label="production_report",
    )
    _assert_foreign_keys(
        _rows(manifest, "mes", "production_report"),
        "operator_id",
        employees,
        label="production_report",
    )
    _assert_foreign_keys(
        _rows(manifest, "mes", "downtime_event"),
        "machine_id",
        machines,
        label="downtime_event",
    )
    _assert_foreign_keys(
        _rows(manifest, "mes", "downtime_event"),
        "work_order_id",
        work_orders,
        label="downtime_event",
    )
    _assert_foreign_keys(
        _rows(manifest, "mes", "batch"),
        "work_order_id",
        work_orders,
        label="batch",
    )
    _assert_foreign_keys(
        _rows(manifest, "mes", "batch"),
        "material_id",
        materials,
        label="batch",
    )
    _assert_foreign_keys(
        _rows(manifest, "mes", "quality_inspection"),
        "work_order_id",
        work_orders,
        label="quality_inspection",
    )
    _assert_foreign_keys(
        _rows(manifest, "mes", "quality_inspection"),
        "batch_id",
        batches,
        label="quality_inspection",
    )
    _assert_foreign_keys(
        _rows(manifest, "mes", "quality_inspection"),
        "inspector_id",
        employees,
        label="quality_inspection",
    )
    _assert_foreign_keys(
        _rows(manifest, "mes", "defect"),
        "quality_inspection_id",
        inspections,
        label="defect",
    )
    _assert_foreign_keys(
        _rows(manifest, "mes", "defect"),
        "owner_id",
        employees,
        label="defect",
    )
    _assert_foreign_keys(
        _rows(manifest, "mes", "maintenance_order"),
        "machine_id",
        machines,
        label="maintenance_order",
    )
    _assert_foreign_keys(
        _rows(manifest, "mes", "maintenance_order"),
        "technician_id",
        employees,
        label="maintenance_order",
    )


def test_crm_and_hrm_referential_integrity(manifest: DemoDataManifest) -> None:
    employees = _ids(_rows(manifest, "hrm", "employee"), "employee_id")
    shifts = _ids(_rows(manifest, "hrm", "shift"), "shift_id")
    skills = _ids(_rows(manifest, "hrm", "skill"), "skill_id")
    customers = _ids(_rows(manifest, "crm", "customer"), "customer_id")
    products = _ids(_rows(manifest, "erp", "product"), "product_id")
    assets = _ids(_rows(manifest, "crm", "installed_asset"), "installed_asset_id")

    _assert_foreign_keys(
        _rows(manifest, "hrm", "employee"),
        "shift_id",
        shifts,
        label="employee",
    )
    _assert_foreign_keys(
        _rows(manifest, "hrm", "shift"),
        "supervisor_id",
        employees,
        label="shift",
    )
    _assert_foreign_keys(
        _rows(manifest, "hrm", "employee_skill"),
        "employee_id",
        employees,
        label="employee_skill",
    )
    _assert_foreign_keys(
        _rows(manifest, "hrm", "employee_skill"),
        "skill_id",
        skills,
        label="employee_skill",
    )
    _assert_foreign_keys(
        _rows(manifest, "hrm", "certification"),
        "employee_id",
        employees,
        label="certification",
    )
    _assert_foreign_keys(
        _rows(manifest, "hrm", "certification"),
        "skill_id",
        skills,
        label="certification",
    )
    _assert_foreign_keys(
        _rows(manifest, "crm", "opportunity"),
        "customer_id",
        customers,
        label="opportunity",
    )
    _assert_foreign_keys(
        _rows(manifest, "crm", "installed_asset"),
        "customer_id",
        customers,
        label="installed_asset",
    )
    _assert_foreign_keys(
        _rows(manifest, "crm", "installed_asset"),
        "product_id",
        products,
        label="installed_asset",
    )
    _assert_foreign_keys(
        _rows(manifest, "crm", "service_ticket"),
        "customer_id",
        customers,
        label="service_ticket",
    )
    _assert_foreign_keys(
        _rows(manifest, "crm", "service_ticket"),
        "installed_asset_id",
        assets,
        label="service_ticket",
    )
    _assert_foreign_keys(
        _rows(manifest, "crm", "service_ticket"),
        "assignee_id",
        employees,
        label="service_ticket",
    )


def test_manifest_trace_is_walkable(manifest: DemoDataManifest) -> None:
    trace = manifest.trace

    customers = _ids(_rows(manifest, "erp", "customer"), "customer_id")
    sales_orders = {row["sales_order_id"]: row for row in _rows(manifest, "erp", "sales_order")}
    sales_lines = {
        row["sales_order_line_id"]: row for row in _rows(manifest, "erp", "sales_order_line")
    }
    production_orders = {
        row["production_order_id"]: row for row in _rows(manifest, "erp", "production_order")
    }
    work_orders = {row["work_order_id"]: row for row in _rows(manifest, "mes", "work_order")}
    work_centers = _ids(_rows(manifest, "mes", "work_center"), "work_center_id")
    machines = _ids(_rows(manifest, "mes", "machine"), "machine_id")
    reports = _rows(manifest, "mes", "production_report")
    batches = {row["batch_id"]: row for row in _rows(manifest, "mes", "batch")}
    inspections = {
        row["quality_inspection_id"]: row for row in _rows(manifest, "mes", "quality_inspection")
    }
    defects = {row["defect_id"]: row for row in _rows(manifest, "mes", "defect")}
    employees = _ids(_rows(manifest, "hrm", "employee"), "employee_id")
    employee_skills = {
        row["employee_skill_id"]: row for row in _rows(manifest, "hrm", "employee_skill")
    }
    certifications = {
        row["certification_id"]: row for row in _rows(manifest, "hrm", "certification")
    }

    assert trace.customer_id in customers
    sales_order = sales_orders[trace.sales_order_id]
    assert sales_order["customer_id"] == trace.customer_id
    assert sales_lines[trace.sales_order_line_id]["sales_order_id"] == trace.sales_order_id

    production_order = production_orders[trace.production_order_id]
    assert production_order["sales_order_id"] == trace.sales_order_id

    work_order = work_orders[trace.work_order_id]
    assert work_order["production_order_id"] == trace.production_order_id
    assert work_order["work_center_id"] == trace.work_center_id
    assert trace.work_center_id in work_centers
    assert trace.machine_id in machines
    assert any(
        report["work_order_id"] == trace.work_order_id and report["machine_id"] == trace.machine_id
        for report in reports
    )

    batch = batches[trace.batch_id]
    assert batch["work_order_id"] == trace.work_order_id

    inspection = inspections[trace.quality_inspection_id]
    assert inspection["batch_id"] == trace.batch_id
    assert inspection["work_order_id"] == trace.work_order_id
    assert inspection["result"] == "fail"

    defect = defects[trace.defect_id]
    assert defect["quality_inspection_id"] == trace.quality_inspection_id
    assert defect["owner_id"] == trace.employee_id
    assert trace.employee_id in employees

    employee_skill = employee_skills[trace.employee_skill_id]
    assert employee_skill["employee_id"] == trace.employee_id
    assert employee_skill["skill_id"] == trace.skill_id

    certification = certifications[trace.certification_id]
    assert certification["employee_id"] == trace.employee_id
    assert certification["skill_id"] == trace.skill_id


def test_work_order_quantity_invariants(manifest: DemoDataManifest) -> None:
    for work_order in _rows(manifest, "mes", "work_order"):
        status = work_order["status"]
        planned = int(work_order["planned_quantity"])
        completed = int(work_order["completed_quantity"])
        scrap = int(work_order["scrap_quantity"])
        assert planned > 0
        assert 0 <= completed <= planned
        assert 0 <= scrap <= planned
        if status in {"created", "released", "cancelled"}:
            assert completed == 0


def test_defect_counts_match_inspections(manifest: DemoDataManifest) -> None:
    defect_counts: dict[str, int] = {}
    for defect in _rows(manifest, "mes", "defect"):
        key = defect["quality_inspection_id"]
        defect_counts[key] = defect_counts.get(key, 0) + 1

    for inspection in _rows(manifest, "mes", "quality_inspection"):
        expected = 0 if inspection["result"] == "pass" else int(inspection["defect_count"])
        assert defect_counts.get(inspection["quality_inspection_id"], 0) == expected


def test_csv_values_are_json_objects(manifest: DemoDataManifest) -> None:
    for row in _rows(manifest, "erp", "customer"):
        assert json.loads(row["billing_address"])["country"] == "CN"
        assert json.loads(row["primary_contact"])["phone"].startswith("138")

    for row in _rows(manifest, "mes", "batch"):
        assert json.loads(row["quantity"])["uom"] == "EA"


def test_no_blank_primary_keys(manifest: DemoDataManifest) -> None:
    for source, tables in EXPECTED_TABLES.items():
        for table in tables:
            info = manifest.table(source, table)
            rows = _rows(manifest, source, table)
            assert all(row[info.primary_key] for row in rows), f"{source}.{table}"
            assert len(_ids(rows, info.primary_key)) == len(rows), f"{source}.{table}"


def test_unknown_seed_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        generate_manufacturing_demo(tmp_path / "bad", seed=1)
