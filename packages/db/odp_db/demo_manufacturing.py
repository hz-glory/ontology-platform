"""Deterministic simulated ERP/MES/CRM/HRM sources for the manufacturing demo.

The generator writes four CSV source trees plus a manifest that records row
counts, primary keys, and a pre-computed trace from a sales order to an
employee qualification. It never contacts the platform database; D3's import
step consumes the generated files through the existing CSV connector.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

DEMO_SEED = 20261101
ANCHOR = datetime(2025, 11, 1, tzinfo=UTC)
WINDOW_DAYS = 365
WINDOW_END = ANCHOR + timedelta(days=WINDOW_DAYS) - timedelta(seconds=1)
DEFAULT_OUTPUT = Path("demo-data/manufacturing")

SOURCE_NAMES = ("erp", "mes", "crm", "hrm")
SOURCE_DISPLAY_NAMES = {
    "erp": "ERP",
    "mes": "MES",
    "crm": "CRM",
    "hrm": "HRM",
}

SITES: tuple[tuple[str, str, str, str], ...] = (
    ("SITE-SH", "上海临港工厂", "SH", "华东"),
    ("SITE-SZ", "苏州工业园工厂", "SZ", "华东"),
    ("SITE-CD", "成都天府工厂", "CD", "西南"),
)

SHIFT_LETTERS = ("A", "B", "C")
SHIFT_NAMES = ("早班", "中班", "夜班")
SHIFT_TIMES = (
    (time(6, 0), time(14, 0)),
    (time(14, 0), time(22, 0)),
    (time(22, 0), time(6, 0)),
)

SURNAMES = (
    "王",
    "李",
    "张",
    "刘",
    "陈",
    "杨",
    "赵",
    "黄",
    "周",
    "吴",
    "徐",
    "孙",
    "胡",
    "朱",
    "高",
    "林",
    "何",
    "郭",
    "马",
    "罗",
    "梁",
    "宋",
    "郑",
    "谢",
    "韩",
    "唐",
    "冯",
    "于",
    "董",
    "萧",
)
GIVEN_NAMES = (
    "伟",
    "芳",
    "娜",
    "敏",
    "静",
    "磊",
    "洋",
    "艳",
    "勇",
    "军",
    "杰",
    "娟",
    "涛",
    "明",
    "超",
    "秀英",
    "霞",
    "平",
    "刚",
    "桂英",
    "文",
    "辉",
    "力",
    "强",
    "鹏",
    "华",
    "健",
    "俊",
    "帆",
    "宁",
)

CITY_NAMES = (
    "上海",
    "苏州",
    "杭州",
    "南京",
    "宁波",
    "合肥",
    "成都",
    "重庆",
    "武汉",
    "西安",
)
COMPANY_PREFIXES = ("华东", "江南", "远航", "恒信", "智造", "精工")
COMPANY_SUFFIXES = (
    "科技有限公司",
    "装备制造有限公司",
    "智能系统有限公司",
    "工业集团",
    "精密部件有限公司",
)

PRODUCT_PREFIXES = (
    "工业机器人",
    "数控机床",
    "伺服驱动",
    "精密减速器",
    "自动化产线",
    "激光切割机",
    "视觉检测站",
    "智能仓储",
    "压铸单元",
    "装配工作站",
)
PRODUCT_SUFFIXES = ("标准型", "高速型", "重载型", "紧凑型", "定制型")

MATERIAL_BASE_NAMES = (
    "铝合金型材",
    "不锈钢板",
    "轴承钢",
    "铜排",
    "伺服电机",
    "控制器",
    "减速机",
    "编码器",
    "线束",
    "密封圈",
    "液压阀",
    "气缸",
    "导轨",
    "丝杠",
    "联轴器",
    "传感器",
    "继电器",
    "接触器",
    "变频器",
    "操作面板",
    "防护罩",
    "紧固件",
    "润滑脂",
    "包装箱",
    "防静电袋",
)

SUPPLIER_PREFIXES = ("华晟", "恒力", "联创", "博远", "新锐", "泰达", "瑞丰", "中科")
SUPPLIER_SUFFIXES = ("金属材料", "自动化部件", "电子科技", "精密机械", "工业服务")

SKILL_NAMES = (
    "数控编程",
    "机器人示教",
    "激光切割操作",
    "焊接作业",
    "装配作业",
    "质量检验",
    "三坐标测量",
    "无损检测",
    "设备点检",
    "预防性维护",
    "故障诊断",
    "电气维修",
    "PLC 调试",
    "安全作业",
    "叉车操作",
    "仓储管理",
    "生产计划",
    "工艺设计",
    "SPC 分析",
    "8D 问题解决",
)

WORK_CENTER_NAMES = ("冲压中心", "焊装中心", "涂装中心", "总装中心", "检测中心")
OPERATION_NAMES = ("备料", "加工", "装配", "检验")
DEFECT_CODES = ("D-DIM", "D-WELD", "D-FIT", "D-SURF", "D-ELEC")
DEFECT_DESCRIPTIONS = (
    "尺寸超出公差范围",
    "焊缝存在气孔",
    "装配间隙超差",
    "表面划伤",
    "电气接线错误",
)
DOWNTIME_REASONS = (
    ("DT-MAT", "material_shortage"),
    ("DT-FAULT", "unplanned"),
    ("DT-CHG", "changeover"),
    ("DT-QLT", "quality"),
    ("DT-PLAN", "planned"),
)
MAINTENANCE_TYPES = ("preventive", "corrective", "predictive", "calibration")


@dataclass(frozen=True, slots=True)
class TableInfo:
    name: str
    file: str
    rows: int
    primary_key: str
    columns: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "file": self.file,
            "rows": self.rows,
            "primaryKey": self.primary_key,
            "columns": list(self.columns),
        }


@dataclass(frozen=True, slots=True)
class SourceInfo:
    name: str
    display_name: str
    tables: tuple[TableInfo, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "displayName": self.display_name,
            "path": self.name,
            "tables": [table.to_dict() for table in self.tables],
        }


@dataclass(frozen=True, slots=True)
class TraceInfo:
    customer_id: str
    sales_order_id: str
    sales_order_line_id: str
    production_order_id: str
    work_order_id: str
    work_center_id: str
    machine_id: str
    batch_id: str
    quality_inspection_id: str
    defect_id: str
    employee_id: str
    employee_skill_id: str
    skill_id: str
    certification_id: str

    def to_dict(self) -> dict[str, str]:
        return {
            "customerId": self.customer_id,
            "salesOrderId": self.sales_order_id,
            "salesOrderLineId": self.sales_order_line_id,
            "productionOrderId": self.production_order_id,
            "workOrderId": self.work_order_id,
            "workCenterId": self.work_center_id,
            "machineId": self.machine_id,
            "batchId": self.batch_id,
            "qualityInspectionId": self.quality_inspection_id,
            "defectId": self.defect_id,
            "employeeId": self.employee_id,
            "employeeSkillId": self.employee_skill_id,
            "skillId": self.skill_id,
            "certificationId": self.certification_id,
        }


@dataclass(frozen=True, slots=True)
class DemoDataManifest:
    output_dir: Path
    seed: int
    anchor: datetime
    window_end: datetime
    sources: tuple[SourceInfo, ...]
    trace: TraceInfo

    def to_dict(self) -> dict[str, Any]:
        return {
            "apiVersion": "odp.demo/v1alpha1",
            "kind": "DemoDataManifest",
            "seed": self.seed,
            "anchor": _iso_timestamp(self.anchor),
            "windowEnd": _iso_timestamp(self.window_end),
            "sources": [source.to_dict() for source in self.sources],
            "trace": self.trace.to_dict(),
        }

    def table(self, source: str, name: str) -> TableInfo:
        for item in self.sources:
            if item.name != source:
                continue
            for table in item.tables:
                if table.name == name:
                    return table
        raise KeyError(f"{source}.{name}")


def _digest(*parts: object) -> int:
    payload = "|".join(str(part) for part in parts).encode("utf-8")
    return int.from_bytes(hashlib.sha256(payload).digest()[:8], "big")


def _fraction(*parts: object) -> float:
    return _digest(*parts) / 2**64


def _index(size: int, *parts: object) -> int:
    """Return a deterministic zero-based index in ``range(size)``."""

    return _digest(*parts) % size


def _int_between(low: int, high: int, *parts: object) -> int:
    return low + _digest(*parts) % (high - low + 1)


def _choice(values: Sequence[Any], *parts: object) -> Any:
    return values[_index(len(values), *parts)]


def _timestamp(*parts: object, max_days: int = WINDOW_DAYS) -> datetime:
    days = _int_between(0, max_days - 1, *parts, "day")
    seconds = _int_between(0, 86399, *parts, "second")
    return ANCHOR + timedelta(days=days, seconds=seconds)


def _after(moment: datetime, *parts: object, max_hours: int = 72) -> datetime:
    return moment + timedelta(seconds=_int_between(1, max_hours * 3600, *parts, "offset"))


def _iso_timestamp(value: datetime) -> str:
    return value.astimezone(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _iso_date(value: datetime | date) -> str:
    if isinstance(value, datetime):
        return value.astimezone(UTC).date().isoformat()
    return value.isoformat()


def _money(amount: float | int) -> dict[str, str]:
    return {"amount": f"{float(amount):.2f}", "currency": "CNY"}


def _quantity(value: float | int, uom: str = "EA") -> dict[str, Any]:
    return {"value": round(float(value), 2), "uom": uom}


def _address(city: str, region: str) -> dict[str, str]:
    return {
        "line1": f"{city}工业园区智能制造路 {_int_between(1, 999, city, region)} 号",
        "line2": "",
        "city": city,
        "region": region,
        "postalCode": f"{_int_between(100000, 699999, city):06d}",
        "country": "CN",
    }


def _contact(name: str, phone_suffix: int) -> dict[str, str]:
    return {
        "name": name,
        "email": f"contact{phone_suffix:03d}@example.cn",
        "phone": f"138{phone_suffix:08d}",
    }


def _csv_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime):
        return _iso_timestamp(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, time):
        return value.isoformat()
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return str(value)


def _write_csv(
    path: Path,
    columns: Sequence[str],
    rows: Iterable[dict[str, Any]],
) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(columns), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({column: _csv_value(row.get(column)) for column in columns})
            count += 1
    return count


def _site(site_index: int) -> tuple[str, str, str, str]:
    return SITES[site_index - 1]


def _site_code(site_index: int) -> str:
    return _site(site_index)[0]


def _site_short(site_index: int) -> str:
    return _site(site_index)[2]


def _employee_id(employee_index: int) -> str:
    return f"EMP-{employee_index:05d}"


def _shift_id(site_index: int, shift_index: int) -> str:
    return f"SHF-{_site_short(site_index)}-{SHIFT_LETTERS[shift_index - 1]}"


def _customer_id(customer_index: int) -> str:
    return f"CUS-{customer_index:05d}"


def _product_id(product_index: int) -> str:
    return f"PRD-{product_index:05d}"


def _material_id(material_index: int) -> str:
    return f"MAT-{material_index:05d}"


def _customer_name(customer_index: int) -> str:
    offset = customer_index - 1
    city = CITY_NAMES[offset % len(CITY_NAMES)]
    prefix = COMPANY_PREFIXES[(offset // len(CITY_NAMES)) % len(COMPANY_PREFIXES)]
    suffix = COMPANY_SUFFIXES[
        (offset // (len(CITY_NAMES) * len(COMPANY_PREFIXES))) % len(COMPANY_SUFFIXES)
    ]
    return f"{city}{prefix}{suffix}"


def _employee_name(employee_index: int) -> str:
    offset = employee_index - 1
    return SURNAMES[offset // len(GIVEN_NAMES)] + GIVEN_NAMES[offset % len(GIVEN_NAMES)]


def _product_name(product_index: int) -> str:
    offset = product_index - 1
    return (
        PRODUCT_PREFIXES[offset % len(PRODUCT_PREFIXES)]
        + PRODUCT_SUFFIXES[offset // len(PRODUCT_PREFIXES)]
    )


def _supplier_name(supplier_index: int) -> str:
    offset = supplier_index - 1
    return (
        SUPPLIER_PREFIXES[offset % len(SUPPLIER_PREFIXES)]
        + SUPPLIER_SUFFIXES[offset // len(SUPPLIER_PREFIXES)]
    )


def _material_name(material_index: int) -> str:
    if material_index <= 50:
        return f"成品料-{_product_name(material_index)}"
    base = MATERIAL_BASE_NAMES[(material_index - 51) % len(MATERIAL_BASE_NAMES)]
    return f"{base}-{material_index:03d}"


def _product_price(product_index: int) -> float:
    return round(25_000 + _int_between(0, 475_000, "product-price", product_index), 2)


def _material_cost(material_index: int) -> float:
    return round(15 + _int_between(0, 4_985, "material-cost", material_index) / 10, 2)


def _employee_department(employee_index: int) -> str:
    if employee_index <= 180:
        return "production"
    if employee_index <= 210:
        return "quality"
    if employee_index <= 240:
        return "maintenance"
    if employee_index <= 264:
        return "sales"
    if employee_index <= 285:
        return "service"
    return "planning"


def _employee_job_title(department: str) -> str:
    return {
        "production": "生产操作员",
        "quality": "质量工程师",
        "maintenance": "设备技术员",
        "sales": "销售经理",
        "service": "服务工程师",
        "planning": "计划专员",
    }[department]


def _employees_by_department(
    employees: Sequence[dict[str, Any]],
    department: str,
) -> tuple[str, ...]:
    return tuple(
        str(employee["employee_id"])
        for employee in employees
        if employee["department"] == department
    )


def _pick_employee(
    pools: dict[str, tuple[str, ...]],
    department: str,
    *parts: object,
    fallback: str = "EMP-00001",
) -> str:
    pool = pools.get(department) or pools.get("production") or (fallback,)
    return pool[_index(len(pool), *parts)]


def _inspection_result(inspection_index: int) -> str:
    if inspection_index == 1:
        return "fail"
    value = _fraction("inspection-result", inspection_index)
    if value < 0.85:
        return "pass"
    if value < 0.95:
        return "conditional"
    return "fail"


def _defect_count(inspection_index: int) -> int:
    if inspection_index == 1:
        return 1
    return _int_between(1, 3, "defect-count", inspection_index)


def _machines_by_work_center() -> dict[int, tuple[int, ...]]:
    machines: dict[int, list[int]] = {index: [] for index in range(1, 16)}
    for machine_index in range(1, 51):
        work_center_index = ((machine_index - 1) % 15) + 1
        machines[work_center_index].append(machine_index)
    return {key: tuple(value) for key, value in machines.items()}


def _work_order_work_center(work_order_index: int) -> int:
    return ((work_order_index - 1) % 15) + 1


def _work_order_machine(
    work_order_index: int,
    machines: dict[int, tuple[int, ...]],
) -> int:
    if work_order_index == 1:
        return 1
    work_center_index = _work_order_work_center(work_order_index)
    options = machines[work_center_index]
    return options[_index(len(options), "work-order-machine", work_order_index)]


def _sales_status(order_index: int) -> str:
    if order_index == 1:
        return "closed"
    value = _fraction("sales-order-status", order_index)
    if value < 0.14:
        return "closed"
    if value < 0.32:
        return "shipped"
    if value < 0.52:
        return "in_production"
    if value < 0.65:
        return "released"
    if value < 0.80:
        return "confirmed"
    if value < 0.92:
        return "draft"
    return "cancelled"


def _production_status(production_index: int) -> str:
    if production_index == 1:
        return "completed"
    value = _fraction("production-order-status", production_index)
    if value < 0.10:
        return "planned"
    if value < 0.28:
        return "released"
    if value < 0.48:
        return "in_progress"
    if value < 0.78:
        return "completed"
    if value < 0.93:
        return "closed"
    return "cancelled"


def _work_order_status(work_order_index: int, production_status: str) -> str:
    if work_order_index == 1:
        return "completed"
    if production_status == "cancelled":
        return "cancelled"
    if production_status == "planned":
        return "created"
    if production_status == "released":
        return "released"
    if production_status == "in_progress":
        value = _fraction("work-order-progress", work_order_index)
        if value < 0.35:
            return "released"
        if value < 0.7:
            return "in_progress"
        if value < 0.82:
            return "paused"
        return "completed"
    return "completed"


def _work_order_info(
    work_order_index: int,
    production_orders: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    production_index = ((work_order_index - 1) // 4) + 1
    production = production_orders[production_index - 1]
    status = _work_order_status(work_order_index, str(production["status"]))
    planned_quantity = max(5, int(production["planned_quantity"]) // 4)
    scrap_quantity = _int_between(0, 2, "work-order-scrap", work_order_index)
    if status == "completed":
        completed_quantity = max(0, planned_quantity - scrap_quantity)
    elif status in {"in_progress", "paused"}:
        completed_quantity = _int_between(
            1,
            max(1, planned_quantity - scrap_quantity),
            "work-order-completed",
            work_order_index,
        )
    else:
        completed_quantity = 0
        if status != "cancelled":
            scrap_quantity = 0
    planned_start = production["planned_start"] + timedelta(days=(work_order_index - 1) % 4)
    planned_end = planned_start + timedelta(days=1)
    actual_start = (
        planned_start + timedelta(hours=_int_between(0, 8, "wo-start", work_order_index))
        if status in {"in_progress", "paused", "completed"}
        else None
    )
    actual_end = (
        actual_start + timedelta(hours=_int_between(6, 30, "wo-end", work_order_index))
        if actual_start is not None and status == "completed"
        else None
    )
    return {
        "work_order_id": f"WO-{work_order_index:05d}",
        "work_order_number": f"WO-{work_order_index:05d}",
        "status": status,
        "planned_quantity": planned_quantity,
        "completed_quantity": completed_quantity,
        "scrap_quantity": min(scrap_quantity, planned_quantity),
        "planned_start": planned_start,
        "planned_end": planned_end,
        "actual_start": actual_start,
        "actual_end": actual_end,
        "production_order_id": production["production_order_id"],
        "work_center_id": f"WC-{_work_order_work_center(work_order_index):05d}",
        "created_at": planned_start - timedelta(days=2),
        "updated_at": actual_end or actual_start or planned_start,
        "product_id": production["product_id"],
        "sales_order_id": production["sales_order_id"],
    }


def _manifest(
    output_dir: Path,
    seed: int,
    tables: dict[str, list[TableInfo]],
) -> DemoDataManifest:
    sources = tuple(
        SourceInfo(
            name=name,
            display_name=SOURCE_DISPLAY_NAMES[name],
            tables=tuple(tables[name]),
        )
        for name in SOURCE_NAMES
    )
    trace = TraceInfo(
        customer_id=_customer_id(1),
        sales_order_id="SO-00001",
        sales_order_line_id="SOL-00001",
        production_order_id="PRO-00001",
        work_order_id="WO-00001",
        work_center_id="WC-00001",
        machine_id="MCH-00001",
        batch_id="BAT-00001",
        quality_inspection_id="QI-00001",
        defect_id="DEF-00001",
        employee_id=_employee_id(1),
        employee_skill_id="ESK-00001",
        skill_id="SKL-01",
        certification_id="CERT-00001",
    )
    return DemoDataManifest(
        output_dir=output_dir,
        seed=seed,
        anchor=ANCHOR,
        window_end=WINDOW_END,
        sources=sources,
        trace=trace,
    )


def _generate_hrm(
    root: Path,
    tables: dict[str, list[TableInfo]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, tuple[str, ...]]]:
    source = "hrm"

    skill_columns = ("skill_id", "skill_code", "name", "category", "status")
    skill_rows = [
        {
            "skill_id": f"SKL-{index:02d}",
            "skill_code": f"SKL-{index:02d}",
            "name": SKILL_NAMES[index - 1],
            "category": (
                "machine_operation"
                if index <= 5
                else "quality"
                if index <= 9
                else "maintenance"
                if index <= 13
                else "programming"
                if index <= 16
                else "safety"
            ),
            "status": "active" if index != 20 else "retired",
        }
        for index in range(1, 21)
    ]
    count = _write_csv(root / source / "skill.csv", skill_columns, skill_rows)
    tables[source].append(TableInfo("skill", "skill.csv", count, "skill_id", skill_columns))

    employee_columns = (
        "employee_id",
        "employee_number",
        "name",
        "department",
        "job_title",
        "status",
        "site_code",
        "hire_date",
        "shift_id",
        "created_at",
        "updated_at",
    )
    employees: list[dict[str, Any]] = []
    for index in range(1, 301):
        site_index = ((index - 1) // 100) + 1
        shift_index = ((index - 1) % 3) + 1
        department = _employee_department(index)
        hire_date = ANCHOR - timedelta(days=_int_between(90, 4_000, "employee-hire", index))
        created_at = datetime(
            hire_date.year,
            hire_date.month,
            hire_date.day,
            8,
            tzinfo=UTC,
        )
        employees.append(
            {
                "employee_id": _employee_id(index),
                "employee_number": f"E{index:05d}",
                "name": _employee_name(index),
                "department": department,
                "job_title": _employee_job_title(department),
                "status": ("active" if index <= 285 else "leave" if index <= 295 else "inactive"),
                "site_code": _site_code(site_index),
                "hire_date": _iso_date(hire_date),
                "shift_id": _shift_id(site_index, shift_index),
                "created_at": _iso_timestamp(created_at),
                "updated_at": _iso_timestamp(created_at + timedelta(days=30)),
            }
        )
    count = _write_csv(root / source / "employee.csv", employee_columns, employees)
    tables[source].append(
        TableInfo("employee", "employee.csv", count, "employee_id", employee_columns)
    )

    shift_columns = (
        "shift_id",
        "shift_code",
        "name",
        "start_time",
        "end_time",
        "site_code",
        "supervisor_id",
    )
    shift_rows: list[dict[str, Any]] = []
    for site_index in range(1, 4):
        for shift_index in range(1, 4):
            start, end = SHIFT_TIMES[shift_index - 1]
            shift_rows.append(
                {
                    "shift_id": _shift_id(site_index, shift_index),
                    "shift_code": f"{_site_short(site_index)}-{SHIFT_LETTERS[shift_index - 1]}",
                    "name": SHIFT_NAMES[shift_index - 1],
                    "start_time": start,
                    "end_time": end,
                    "site_code": _site_code(site_index),
                    "supervisor_id": _employee_id((site_index - 1) * 100 + 1),
                }
            )
    count = _write_csv(root / source / "shift.csv", shift_columns, shift_rows)
    tables[source].append(TableInfo("shift", "shift.csv", count, "shift_id", shift_columns))

    employee_skill_columns = (
        "employee_skill_id",
        "record_number",
        "proficiency",
        "certified_at",
        "expires_at",
        "employee_id",
        "skill_id",
    )
    employee_skill_rows: list[dict[str, Any]] = []
    record_index = 1
    for employee_index in range(1, 301):
        for level in range(3):
            skill_index = ((employee_index - 1 + level * 7) % 20) + 1
            certified_at = ANCHOR - timedelta(
                days=_int_between(30, 1_200, "skill-certified", employee_index, level)
            )
            employee_skill_rows.append(
                {
                    "employee_skill_id": f"ESK-{record_index:05d}",
                    "record_number": f"ESK-{record_index:05d}",
                    "proficiency": ("trainee", "qualified", "expert")[
                        _index(3, "skill-level", employee_index, level)
                    ],
                    "certified_at": _iso_date(certified_at),
                    "expires_at": _iso_date(certified_at + timedelta(days=730)),
                    "employee_id": _employee_id(employee_index),
                    "skill_id": f"SKL-{skill_index:02d}",
                }
            )
            record_index += 1
    count = _write_csv(
        root / source / "employee_skill.csv",
        employee_skill_columns,
        employee_skill_rows,
    )
    tables[source].append(
        TableInfo(
            "employee_skill",
            "employee_skill.csv",
            count,
            "employee_skill_id",
            employee_skill_columns,
        )
    )

    certification_columns = (
        "certification_id",
        "certification_code",
        "name",
        "issuer",
        "issued_at",
        "expires_at",
        "employee_id",
        "skill_id",
    )
    certification_rows: list[dict[str, Any]] = []
    for employee_index in range(1, 301):
        skill_index = ((employee_index - 1) % 20) + 1
        issued_at = ANCHOR - timedelta(
            days=_int_between(60, 1_000, "certification-issued", employee_index)
        )
        certification_rows.append(
            {
                "certification_id": f"CERT-{employee_index:05d}",
                "certification_code": f"CERT-{employee_index:05d}",
                "name": f"{SKILL_NAMES[skill_index - 1]}资格认证",
                "issuer": "中国机械工业联合会",
                "issued_at": _iso_date(issued_at),
                "expires_at": _iso_date(issued_at + timedelta(days=1_095)),
                "employee_id": _employee_id(employee_index),
                "skill_id": f"SKL-{skill_index:02d}",
            }
        )
    count = _write_csv(
        root / source / "certification.csv",
        certification_columns,
        certification_rows,
    )
    tables[source].append(
        TableInfo(
            "certification",
            "certification.csv",
            count,
            "certification_id",
            certification_columns,
        )
    )

    pools = {
        department: _employees_by_department(employees, department)
        for department in (
            "production",
            "quality",
            "maintenance",
            "sales",
            "service",
            "planning",
        )
    }
    return employees, shift_rows, pools


def _generate_erp(
    root: Path,
    tables: dict[str, list[TableInfo]],
    employees: Sequence[dict[str, Any]],
    pools: dict[str, tuple[str, ...]],
) -> list[dict[str, Any]]:
    source = "erp"

    customer_columns = (
        "customer_id",
        "customer_number",
        "name",
        "segment",
        "country",
        "status",
        "credit_limit",
        "billing_address",
        "primary_contact",
        "created_at",
        "updated_at",
    )
    customer_rows: list[dict[str, Any]] = []
    for index in range(1, 301):
        created_at = ANCHOR - timedelta(days=_int_between(30, 1_500, "customer-age", index))
        city = CITY_NAMES[(index - 1) % len(CITY_NAMES)]
        region = "华东" if city in {"上海", "苏州", "杭州", "南京", "宁波", "合肥"} else "其他"
        customer_rows.append(
            {
                "customer_id": _customer_id(index),
                "customer_number": f"C-{index:05d}",
                "name": _customer_name(index),
                "segment": ("enterprise", "mid_market", "smb")[
                    _index(3, "customer-segment", index)
                ],
                "country": "CN",
                "status": "active" if index <= 285 else "inactive",
                "credit_limit": _money(_int_between(100_000, 10_000_000, "credit", index)),
                "billing_address": _address(city, region),
                "primary_contact": _contact(_employee_name(index), index),
                "created_at": _iso_timestamp(created_at),
                "updated_at": _iso_timestamp(
                    created_at + timedelta(days=_int_between(1, 300, "customer-update", index))
                ),
            }
        )
    count = _write_csv(root / source / "customer.csv", customer_columns, customer_rows)
    tables[source].append(
        TableInfo("customer", "customer.csv", count, "customer_id", customer_columns)
    )

    supplier_columns = (
        "supplier_id",
        "supplier_code",
        "name",
        "status",
        "risk_tier",
        "lead_time_days",
        "address",
        "primary_contact",
    )
    supplier_rows: list[dict[str, Any]] = []
    for index in range(1, 41):
        city = CITY_NAMES[(index - 1) % len(CITY_NAMES)]
        supplier_rows.append(
            {
                "supplier_id": f"SUP-{index:05d}",
                "supplier_code": f"SUP-{index:05d}",
                "name": _supplier_name(index),
                "status": "active" if index <= 36 else "onboarding",
                "risk_tier": ("low", "medium", "high")[_index(3, "supplier-risk", index)],
                "lead_time_days": _int_between(3, 45, "supplier-lead", index),
                "address": _address(city, "华东" if index <= 25 else "其他"),
                "primary_contact": _contact(_employee_name(index), 500 + index),
            }
        )
    count = _write_csv(root / source / "supplier.csv", supplier_columns, supplier_rows)
    tables[source].append(
        TableInfo("supplier", "supplier.csv", count, "supplier_id", supplier_columns)
    )

    material_columns = (
        "material_id",
        "material_code",
        "name",
        "material_type",
        "uom",
        "standard_cost",
        "safety_stock",
        "status",
    )
    material_rows: list[dict[str, Any]] = []
    for index in range(1, 301):
        material_rows.append(
            {
                "material_id": _material_id(index),
                "material_code": f"M-{index:05d}",
                "name": _material_name(index),
                "material_type": (
                    "component"
                    if index <= 230
                    else "raw"
                    if index <= 280
                    else "packaging"
                    if index <= 295
                    else "consumable"
                ),
                "uom": ("EA", "KG", "M")[_index(3, "material-uom", index)],
                "standard_cost": _money(_material_cost(index)),
                "safety_stock": _int_between(10, 500, "safety-stock", index),
                "status": "active" if index <= 290 else "blocked",
            }
        )
    count = _write_csv(root / source / "material.csv", material_columns, material_rows)
    tables[source].append(
        TableInfo("material", "material.csv", count, "material_id", material_columns)
    )

    product_columns = (
        "product_id",
        "sku",
        "name",
        "category",
        "status",
        "list_price",
        "uom",
        "material_id",
    )
    product_rows: list[dict[str, Any]] = []
    for index in range(1, 51):
        product_rows.append(
            {
                "product_id": _product_id(index),
                "sku": f"SKU-{index:05d}",
                "name": _product_name(index),
                "category": (
                    "finished_good"
                    if index <= 40
                    else "subassembly"
                    if index <= 48
                    else "spare_part"
                ),
                "status": "active" if index <= 47 else "phase_out",
                "list_price": _money(_product_price(index)),
                "uom": "EA",
                "material_id": _material_id(index),
            }
        )
    count = _write_csv(root / source / "product.csv", product_columns, product_rows)
    tables[source].append(TableInfo("product", "product.csv", count, "product_id", product_columns))

    bom_columns = (
        "bom_id",
        "bom_code",
        "version",
        "status",
        "product_id",
        "effective_from",
    )
    bom_rows = [
        {
            "bom_id": f"BOM-{index:05d}",
            "bom_code": f"BOM-{_product_id(index)}",
            "version": "1.0",
            "status": "active",
            "product_id": _product_id(index),
            "effective_from": "2025-01-01",
        }
        for index in range(1, 51)
    ]
    count = _write_csv(root / source / "bill_of_material.csv", bom_columns, bom_rows)
    tables[source].append(
        TableInfo(
            "bill_of_material",
            "bill_of_material.csv",
            count,
            "bom_id",
            bom_columns,
        )
    )

    component_columns = (
        "bom_component_id",
        "component_number",
        "quantity",
        "scrap_rate",
        "bom_id",
        "material_id",
    )
    component_rows: list[dict[str, Any]] = []
    component_index = 1
    for bom_index in range(1, 51):
        component_count = _int_between(3, 6, "bom-components", bom_index)
        for line in range(1, component_count + 1):
            material_index = 51 + _index(250, "bom-material", bom_index, line)
            component_rows.append(
                {
                    "bom_component_id": f"BMC-{component_index:06d}",
                    "component_number": f"{line:03d}",
                    "quantity": _quantity(_int_between(1, 20, "bom-quantity", bom_index, line)),
                    "scrap_rate": round(
                        _int_between(1, 80, "bom-scrap", bom_index, line) / 1000, 3
                    ),
                    "bom_id": f"BOM-{bom_index:05d}",
                    "material_id": _material_id(material_index),
                }
            )
            component_index += 1
    count = _write_csv(root / source / "bom_component.csv", component_columns, component_rows)
    tables[source].append(
        TableInfo(
            "bom_component",
            "bom_component.csv",
            count,
            "bom_component_id",
            component_columns,
        )
    )

    warehouse_columns = ("warehouse_id", "code", "name", "site_code", "region", "address")
    warehouse_rows: list[dict[str, Any]] = []
    for site_index in range(1, 4):
        site_code, site_name, _, region = _site(site_index)
        for slot in range(1, 3):
            warehouse_index = (site_index - 1) * 2 + slot
            warehouse_rows.append(
                {
                    "warehouse_id": f"WH-{warehouse_index:05d}",
                    "code": f"WH-{_site_short(site_index)}-{slot:02d}",
                    "name": f"{site_name}仓库{slot}",
                    "site_code": site_code,
                    "region": region,
                    "address": _address(CITY_NAMES[site_index - 1], region),
                }
            )
    count = _write_csv(root / source / "warehouse.csv", warehouse_columns, warehouse_rows)
    tables[source].append(
        TableInfo("warehouse", "warehouse.csv", count, "warehouse_id", warehouse_columns)
    )

    inventory_columns = (
        "inventory_balance_id",
        "balance_code",
        "on_hand_quantity",
        "reserved_quantity",
        "available_quantity",
        "as_of",
        "material_id",
        "warehouse_id",
    )
    inventory_rows: list[dict[str, Any]] = []
    inventory_index = 1
    for material_index in range(1, 301):
        for warehouse_index in range(1, 7):
            on_hand = _int_between(0, 2_000, "inventory", material_index, warehouse_index)
            reserved = _int_between(
                0, on_hand, "inventory-reserved", material_index, warehouse_index
            )
            inventory_rows.append(
                {
                    "inventory_balance_id": f"INV-{inventory_index:06d}",
                    "balance_code": f"INV-{_material_id(material_index)}-WH-{warehouse_index:03d}",
                    "on_hand_quantity": on_hand,
                    "reserved_quantity": reserved,
                    "available_quantity": on_hand - reserved,
                    "as_of": _iso_timestamp(WINDOW_END - timedelta(days=1)),
                    "material_id": _material_id(material_index),
                    "warehouse_id": f"WH-{warehouse_index:05d}",
                }
            )
            inventory_index += 1
    count = _write_csv(
        root / source / "inventory_balance.csv",
        inventory_columns,
        inventory_rows,
    )
    tables[source].append(
        TableInfo(
            "inventory_balance",
            "inventory_balance.csv",
            count,
            "inventory_balance_id",
            inventory_columns,
        )
    )

    purchase_order_columns = (
        "purchase_order_id",
        "po_number",
        "status",
        "order_date",
        "expected_date",
        "total_amount",
        "supplier_id",
        "buyer_id",
        "approved_at",
    )
    purchase_line_columns = (
        "purchase_order_line_id",
        "line_number",
        "quantity",
        "received_quantity",
        "unit_price",
        "purchase_order_id",
        "material_id",
    )
    purchase_orders: list[dict[str, Any]] = []
    purchase_lines: list[dict[str, Any]] = []
    line_index = 1
    for index in range(1, 801):
        supplier_index = _index(40, "po-supplier", index) + 1
        order_date = _timestamp("po-date", index)
        status_value = _fraction("po-status", index)
        status = (
            "closed"
            if status_value < 0.22
            else "received"
            if status_value < 0.55
            else "approved"
            if status_value < 0.75
            else "pending_approval"
            if status_value < 0.9
            else "cancelled"
        )
        line_count = _int_between(1, 3, "po-lines", index)
        total = 0.0
        for line in range(1, line_count + 1):
            material_index = _index(300, "po-material", index, line) + 1
            quantity = _int_between(10, 500, "po-quantity", index, line)
            unit_price = _material_cost(material_index)
            total += quantity * unit_price
            purchase_lines.append(
                {
                    "purchase_order_line_id": f"POL-{line_index:06d}",
                    "line_number": f"{line * 10:03d}",
                    "quantity": quantity,
                    "received_quantity": (quantity if status in {"received", "closed"} else 0),
                    "unit_price": _money(unit_price),
                    "purchase_order_id": f"PO-{index:05d}",
                    "material_id": _material_id(material_index),
                }
            )
            line_index += 1
        purchase_orders.append(
            {
                "purchase_order_id": f"PO-{index:05d}",
                "po_number": f"PO-{index:05d}",
                "status": status,
                "order_date": _iso_date(order_date),
                "expected_date": _iso_date(
                    order_date + timedelta(days=_int_between(7, 45, "po-expected", index))
                ),
                "total_amount": _money(total),
                "supplier_id": f"SUP-{supplier_index:05d}",
                "buyer_id": _pick_employee(pools, "planning", "po-buyer", index),
                "approved_at": (
                    _iso_timestamp(_after(order_date, "po-approved", index))
                    if status in {"approved", "received", "closed"}
                    else ""
                ),
            }
        )
    count = _write_csv(
        root / source / "purchase_order.csv",
        purchase_order_columns,
        purchase_orders,
    )
    tables[source].append(
        TableInfo(
            "purchase_order",
            "purchase_order.csv",
            count,
            "purchase_order_id",
            purchase_order_columns,
        )
    )
    count = _write_csv(
        root / source / "purchase_order_line.csv",
        purchase_line_columns,
        purchase_lines,
    )
    tables[source].append(
        TableInfo(
            "purchase_order_line",
            "purchase_order_line.csv",
            count,
            "purchase_order_line_id",
            purchase_line_columns,
        )
    )

    sales_order_columns = (
        "sales_order_id",
        "order_number",
        "status",
        "order_date",
        "requested_date",
        "total_amount",
        "customer_id",
        "sales_rep_id",
        "confirmed_at",
        "released_at",
        "created_at",
        "updated_at",
    )
    sales_line_columns = (
        "sales_order_line_id",
        "line_number",
        "quantity",
        "unit_price",
        "line_amount",
        "status",
        "sales_order_id",
        "product_id",
    )
    sales_orders: list[dict[str, Any]] = []
    sales_lines: list[dict[str, Any]] = []
    order_metadata: list[dict[str, Any]] = []
    line_index = 1
    for index in range(1, 2_001):
        order_timestamp = _timestamp("sales-order-date", index)
        status = _sales_status(index)
        line_count = _int_between(1, 3, "sales-order-lines", index)
        total = 0.0
        first_product = 1
        first_quantity = 1
        for line in range(1, line_count + 1):
            product_index = _index(50, "sales-order-product", index, line) + 1
            quantity = _int_between(1, 20, "sales-order-quantity", index, line)
            price = _product_price(product_index)
            amount = quantity * price
            total += amount
            if line == 1:
                first_product = product_index
                first_quantity = quantity
            sales_lines.append(
                {
                    "sales_order_line_id": f"SOL-{line_index:05d}",
                    "line_number": f"{line * 10:03d}",
                    "quantity": quantity,
                    "unit_price": _money(price),
                    "line_amount": _money(amount),
                    "status": (
                        "cancelled"
                        if status == "cancelled"
                        else "fulfilled"
                        if status in {"closed", "shipped"}
                        else "released"
                        if status in {"released", "in_production"}
                        else "open"
                    ),
                    "sales_order_id": f"SO-{index:05d}",
                    "product_id": _product_id(product_index),
                }
            )
            line_index += 1
        confirmed_at = (
            _iso_timestamp(_after(order_timestamp, "sales-confirm", index, max_hours=24))
            if status in {"confirmed", "released", "in_production", "shipped", "closed"}
            else ""
        )
        released_at = (
            _iso_timestamp(_after(order_timestamp, "sales-release", index, max_hours=96))
            if status in {"released", "in_production", "shipped", "closed"}
            else ""
        )
        sales_orders.append(
            {
                "sales_order_id": f"SO-{index:05d}",
                "order_number": f"SO-{index:05d}",
                "status": status,
                "order_date": _iso_date(order_timestamp),
                "requested_date": _iso_date(
                    order_timestamp + timedelta(days=_int_between(7, 60, "requested", index))
                ),
                "total_amount": _money(total),
                "customer_id": (
                    _customer_id(1)
                    if index == 1
                    else _customer_id(_index(300, "sales-customer", index) + 1)
                ),
                "sales_rep_id": _pick_employee(pools, "sales", "sales-rep", index),
                "confirmed_at": confirmed_at,
                "released_at": released_at,
                "created_at": _iso_timestamp(order_timestamp),
                "updated_at": _iso_timestamp(
                    _after(order_timestamp, "sales-update", index, max_hours=240)
                ),
            }
        )
        order_metadata.append(
            {
                "sales_order_id": f"SO-{index:05d}",
                "first_product": first_product,
                "first_quantity": first_quantity,
                "order_timestamp": order_timestamp,
                "status": status,
            }
        )
    count = _write_csv(
        root / source / "sales_order.csv",
        sales_order_columns,
        sales_orders,
    )
    tables[source].append(
        TableInfo("sales_order", "sales_order.csv", count, "sales_order_id", sales_order_columns)
    )
    count = _write_csv(
        root / source / "sales_order_line.csv",
        sales_line_columns,
        sales_lines,
    )
    tables[source].append(
        TableInfo(
            "sales_order_line",
            "sales_order_line.csv",
            count,
            "sales_order_line_id",
            sales_line_columns,
        )
    )

    production_columns = (
        "production_order_id",
        "order_number",
        "status",
        "planned_start",
        "planned_end",
        "planned_quantity",
        "completed_quantity",
        "product_id",
        "sales_order_id",
        "released_at",
        "created_at",
        "updated_at",
    )
    production_orders: list[dict[str, Any]] = []
    for index in range(1, 5_001):
        order = order_metadata[(index - 1) % len(order_metadata)]
        status = _production_status(index)
        planned_quantity = max(
            10,
            int(order["first_quantity"]) * _int_between(4, 12, "production-multiplier", index),
        )
        planned_start = order["order_timestamp"] + timedelta(
            days=_int_between(1, 20, "production-start", index)
        )
        completed_quantity = (
            planned_quantity
            if status in {"completed", "closed"}
            else _int_between(0, planned_quantity, "production-completed", index)
            if status == "in_progress"
            else 0
        )
        production_orders.append(
            {
                "production_order_id": f"PRO-{index:05d}",
                "order_number": f"PRO-{index:05d}",
                "status": status,
                "planned_start": planned_start,
                "planned_end": planned_start
                + timedelta(days=_int_between(3, 15, "production-duration", index)),
                "planned_quantity": planned_quantity,
                "completed_quantity": completed_quantity,
                "product_id": _product_id(int(order["first_product"])),
                "sales_order_id": str(order["sales_order_id"]),
                "released_at": (
                    _iso_timestamp(_after(order["order_timestamp"], "production-release", index))
                    if status in {"released", "in_progress", "completed", "closed"}
                    else ""
                ),
                "created_at": _iso_timestamp(order["order_timestamp"] + timedelta(days=1)),
                "updated_at": _iso_timestamp(
                    planned_start + timedelta(days=_int_between(1, 20, "production-update", index))
                ),
            }
        )
    count = _write_csv(
        root / source / "production_order.csv",
        production_columns,
        production_orders,
    )
    tables[source].append(
        TableInfo(
            "production_order",
            "production_order.csv",
            count,
            "production_order_id",
            production_columns,
        )
    )
    return production_orders


def _generate_mes(
    root: Path,
    tables: dict[str, list[TableInfo]],
    production_orders: Sequence[dict[str, Any]],
    pools: dict[str, tuple[str, ...]],
) -> None:
    source = "mes"
    machines = _machines_by_work_center()

    work_center_columns = (
        "work_center_id",
        "code",
        "name",
        "site_code",
        "capacity_per_hour",
        "status",
        "supervisor_id",
    )
    work_center_rows: list[dict[str, Any]] = []
    for index in range(1, 16):
        site_index = ((index - 1) // 5) + 1
        work_center_rows.append(
            {
                "work_center_id": f"WC-{index:05d}",
                "code": f"WC-{_site_short(site_index)}-{((index - 1) % 5) + 1:02d}",
                "name": f"{_site(site_index)[1]}{WORK_CENTER_NAMES[(index - 1) % 5]}",
                "site_code": _site_code(site_index),
                "capacity_per_hour": round(_int_between(20, 120, "wc-capacity", index) / 1.0, 1),
                "status": "active" if index != 14 else "constrained",
                "supervisor_id": _employee_id((site_index - 1) * 100 + 1),
            }
        )
    count = _write_csv(
        root / source / "work_center.csv",
        work_center_columns,
        work_center_rows,
    )
    tables[source].append(
        TableInfo(
            "work_center",
            "work_center.csv",
            count,
            "work_center_id",
            work_center_columns,
        )
    )

    machine_columns = (
        "machine_id",
        "asset_tag",
        "name",
        "model",
        "manufacturer",
        "status",
        "installed_at",
        "work_center_id",
    )
    machine_rows: list[dict[str, Any]] = []
    for index in range(1, 51):
        work_center_index = ((index - 1) % 15) + 1
        installed_at = ANCHOR - timedelta(days=_int_between(120, 3_000, "machine-age", index))
        machine_rows.append(
            {
                "machine_id": f"MCH-{index:05d}",
                "asset_tag": f"MCH-{index:05d}",
                "name": f"{WORK_CENTER_NAMES[(work_center_index - 1) % 5]}设备{index:02d}",
                "model": f"MX-{_int_between(100, 999, 'machine-model', index)}",
                "manufacturer": ("发那科", "西门子", "三菱", "汇川")[
                    _index(4, "machine-maker", index)
                ],
                "status": ("running", "idle", "maintenance", "faulted")[
                    _index(4, "machine-status", index)
                ],
                "installed_at": _iso_date(installed_at),
                "work_center_id": f"WC-{work_center_index:05d}",
            }
        )
    count = _write_csv(root / source / "machine.csv", machine_columns, machine_rows)
    tables[source].append(TableInfo("machine", "machine.csv", count, "machine_id", machine_columns))

    work_order_columns = (
        "work_order_id",
        "work_order_number",
        "status",
        "planned_quantity",
        "completed_quantity",
        "scrap_quantity",
        "planned_start",
        "planned_end",
        "actual_start",
        "actual_end",
        "production_order_id",
        "work_center_id",
        "created_at",
        "updated_at",
    )
    work_order_rows = (_work_order_info(index, production_orders) for index in range(1, 20_001))
    count = _write_csv(
        root / source / "work_order.csv",
        work_order_columns,
        (
            {
                "work_order_id": row["work_order_id"],
                "work_order_number": row["work_order_number"],
                "status": row["status"],
                "planned_quantity": row["planned_quantity"],
                "completed_quantity": row["completed_quantity"],
                "scrap_quantity": row["scrap_quantity"],
                "planned_start": row["planned_start"],
                "planned_end": row["planned_end"],
                "actual_start": row["actual_start"],
                "actual_end": row["actual_end"],
                "production_order_id": row["production_order_id"],
                "work_center_id": row["work_center_id"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
            for row in work_order_rows
        ),
    )
    tables[source].append(
        TableInfo(
            "work_order",
            "work_order.csv",
            count,
            "work_order_id",
            work_order_columns,
        )
    )

    operation_columns = (
        "operation_id",
        "sequence_number",
        "name",
        "status",
        "planned_minutes",
        "actual_minutes",
        "work_order_id",
        "work_center_id",
    )

    def operation_rows() -> Iterable[dict[str, Any]]:
        operation_index = 1
        for work_order_index in range(1, 20_001):
            work_order = _work_order_info(work_order_index, production_orders)
            for step in range(1, 5):
                if work_order["status"] == "completed":
                    status = "completed"
                elif work_order["status"] in {"in_progress", "paused"}:
                    status = "completed" if step == 1 else "in_progress" if step == 2 else "pending"
                elif work_order["status"] == "cancelled":
                    status = "skipped"
                else:
                    status = "pending"
                planned_minutes = _int_between(15, 180, "operation-minutes", work_order_index, step)
                yield {
                    "operation_id": f"OPR-{operation_index:06d}",
                    "sequence_number": f"{step * 10:03d}",
                    "name": OPERATION_NAMES[step - 1],
                    "status": status,
                    "planned_minutes": planned_minutes,
                    "actual_minutes": (
                        planned_minutes
                        + _int_between(-10, 40, "operation-actual", work_order_index, step)
                        if status == "completed"
                        else ""
                    ),
                    "work_order_id": work_order["work_order_id"],
                    "work_center_id": f"WC-{((work_order_index + step) % 15) + 1:05d}",
                }
                operation_index += 1

    count = _write_csv(root / source / "operation.csv", operation_columns, operation_rows())
    tables[source].append(
        TableInfo("operation", "operation.csv", count, "operation_id", operation_columns)
    )

    report_columns = (
        "production_report_id",
        "report_number",
        "reported_at",
        "good_quantity",
        "scrap_quantity",
        "operator_id",
        "work_order_id",
        "machine_id",
    )

    def report_rows() -> Iterable[dict[str, Any]]:
        report_index = 1
        for work_order_index in range(1, 20_001):
            work_order = _work_order_info(work_order_index, production_orders)
            completed = int(work_order["completed_quantity"])
            scrap = int(work_order["scrap_quantity"])
            first_good = completed // 2
            second_good = completed - first_good
            first_scrap = scrap // 2
            second_scrap = scrap - first_scrap
            machine_id = f"MCH-{_work_order_machine(work_order_index, machines):05d}"
            for part, good, bad in ((1, first_good, first_scrap), (2, second_good, second_scrap)):
                yield {
                    "production_report_id": f"RPT-{report_index:06d}",
                    "report_number": f"RPT-{report_index:06d}",
                    "reported_at": _iso_timestamp(
                        work_order["planned_start"]
                        + timedelta(
                            hours=6 * part
                            + _int_between(0, 4, "report-hour", work_order_index, part)
                        )
                    ),
                    "good_quantity": good,
                    "scrap_quantity": bad,
                    "operator_id": _pick_employee(
                        pools, "production", "report-operator", work_order_index, part
                    ),
                    "work_order_id": work_order["work_order_id"],
                    "machine_id": machine_id,
                }
                report_index += 1

    count = _write_csv(
        root / source / "production_report.csv",
        report_columns,
        report_rows(),
    )
    tables[source].append(
        TableInfo(
            "production_report",
            "production_report.csv",
            count,
            "production_report_id",
            report_columns,
        )
    )

    downtime_columns = (
        "downtime_event_id",
        "event_number",
        "reason_code",
        "category",
        "started_at",
        "ended_at",
        "duration_minutes",
        "machine_id",
        "work_order_id",
    )
    downtime_rows: list[dict[str, Any]] = []
    for index in range(1, 4_001):
        machine_index = 1 if index == 1 else _index(50, "downtime-machine", index) + 1
        started_at = _timestamp("downtime-start", index)
        duration = _int_between(5, 480, "downtime-duration", index)
        reason_code, category = DOWNTIME_REASONS[
            _index(len(DOWNTIME_REASONS), "downtime-reason", index)
        ]
        downtime_rows.append(
            {
                "downtime_event_id": f"DT-{index:06d}",
                "event_number": f"DT-{index:06d}",
                "reason_code": reason_code,
                "category": category,
                "started_at": _iso_timestamp(started_at),
                "ended_at": _iso_timestamp(started_at + timedelta(minutes=duration)),
                "duration_minutes": duration,
                "machine_id": f"MCH-{machine_index:05d}",
                "work_order_id": f"WO-{1 if index == 1 else (index * 7) % 20_000 + 1:05d}",
            }
        )
    count = _write_csv(
        root / source / "downtime_event.csv",
        downtime_columns,
        downtime_rows,
    )
    tables[source].append(
        TableInfo(
            "downtime_event",
            "downtime_event.csv",
            count,
            "downtime_event_id",
            downtime_columns,
        )
    )

    batch_columns = (
        "batch_id",
        "batch_number",
        "status",
        "produced_at",
        "expiry_date",
        "quantity",
        "quarantine_reason",
        "quarantined_at",
        "work_order_id",
        "material_id",
    )

    def batch_rows() -> Iterable[dict[str, Any]]:
        for work_order_index in range(1, 20_001):
            work_order = _work_order_info(work_order_index, production_orders)
            status = (
                "released"
                if work_order["status"] == "completed"
                else "in_process"
                if work_order["status"] in {"in_progress", "paused"}
                else "quarantined"
                if work_order_index != 1 and _fraction("batch-quarantine", work_order_index) < 0.02
                else "in_process"
            )
            produced_at = work_order["planned_start"] + timedelta(
                hours=_int_between(2, 20, "batch-produced", work_order_index)
            )
            product_index = int(str(work_order["product_id"]).split("-")[-1])
            quantity_value = (
                work_order["completed_quantity"]
                if int(work_order["completed_quantity"]) > 0
                else work_order["planned_quantity"]
            )
            yield {
                "batch_id": f"BAT-{work_order_index:05d}",
                "batch_number": f"BAT-{work_order_index:05d}",
                "status": status,
                "produced_at": _iso_timestamp(produced_at),
                "expiry_date": _iso_date(produced_at + timedelta(days=180)),
                "quantity": _quantity(quantity_value),
                "quarantine_reason": "质量异常隔离" if status == "quarantined" else "",
                "quarantined_at": (
                    _iso_timestamp(produced_at + timedelta(hours=4))
                    if status == "quarantined"
                    else ""
                ),
                "work_order_id": work_order["work_order_id"],
                "material_id": _material_id(product_index),
            }

    count = _write_csv(root / source / "batch.csv", batch_columns, batch_rows())
    tables[source].append(TableInfo("batch", "batch.csv", count, "batch_id", batch_columns))

    inspection_columns = (
        "quality_inspection_id",
        "inspection_number",
        "inspected_at",
        "result",
        "sample_size",
        "defect_count",
        "work_order_id",
        "batch_id",
        "inspector_id",
    )

    def inspection_rows() -> Iterable[dict[str, Any]]:
        for index in range(1, 20_001):
            work_order = _work_order_info(index, production_orders)
            result = _inspection_result(index)
            produced_at = work_order["planned_start"] + timedelta(
                hours=_int_between(2, 20, "batch-produced", index)
            )
            yield {
                "quality_inspection_id": f"QI-{index:05d}",
                "inspection_number": f"QI-{index:05d}",
                "inspected_at": _iso_timestamp(produced_at + timedelta(hours=2)),
                "result": result,
                "sample_size": _int_between(5, 50, "inspection-sample", index),
                "defect_count": 0 if result == "pass" else _defect_count(index),
                "work_order_id": work_order["work_order_id"],
                "batch_id": f"BAT-{index:05d}",
                "inspector_id": _pick_employee(pools, "quality", "inspection-inspector", index),
            }

    count = _write_csv(
        root / source / "quality_inspection.csv",
        inspection_columns,
        inspection_rows(),
    )
    tables[source].append(
        TableInfo(
            "quality_inspection",
            "quality_inspection.csv",
            count,
            "quality_inspection_id",
            inspection_columns,
        )
    )

    defect_columns = (
        "defect_id",
        "defect_number",
        "defect_code",
        "description",
        "severity",
        "detected_at",
        "quantity",
        "quality_inspection_id",
        "owner_id",
    )

    def defect_rows() -> Iterable[dict[str, Any]]:
        defect_index = 1
        for inspection_index in range(1, 20_001):
            result = _inspection_result(inspection_index)
            if result == "pass":
                continue
            defect_count = _defect_count(inspection_index)
            work_order = _work_order_info(inspection_index, production_orders)
            inspected_at = work_order["planned_start"] + timedelta(
                hours=_int_between(4, 22, "defect-inspected", inspection_index)
            )
            for part in range(1, defect_count + 1):
                code_index = (
                    2
                    if inspection_index == 1
                    else _index(len(DEFECT_CODES), "defect-code", inspection_index, part)
                )
                yield {
                    "defect_id": f"DEF-{defect_index:05d}",
                    "defect_number": f"DEF-{defect_index:05d}",
                    "defect_code": DEFECT_CODES[code_index],
                    "description": DEFECT_DESCRIPTIONS[code_index],
                    "severity": (
                        "critical"
                        if inspection_index == 1
                        else ("minor", "major", "critical")[
                            _index(3, "defect-severity", inspection_index, part)
                        ]
                    ),
                    "detected_at": _iso_timestamp(inspected_at),
                    "quantity": _int_between(1, 5, "defect-quantity", inspection_index, part),
                    "quality_inspection_id": f"QI-{inspection_index:05d}",
                    "owner_id": (
                        _employee_id(1)
                        if inspection_index == 1
                        else _pick_employee(
                            pools,
                            "quality",
                            "defect-owner",
                            inspection_index,
                            part,
                        )
                    ),
                }
                defect_index += 1

    count = _write_csv(root / source / "defect.csv", defect_columns, defect_rows())
    tables[source].append(TableInfo("defect", "defect.csv", count, "defect_id", defect_columns))

    maintenance_columns = (
        "maintenance_order_id",
        "order_number",
        "maintenance_type",
        "status",
        "scheduled_start",
        "completed_at",
        "maintenance_window",
        "notes",
        "machine_id",
        "technician_id",
    )
    maintenance_rows: list[dict[str, Any]] = []
    for index in range(1, 601):
        machine_index = ((index - 1) // 12) + 1
        scheduled_start = ANCHOR + timedelta(
            days=((index - 1) % 12) * 30 + _int_between(0, 10, "maintenance-day", index)
        )
        status_value = _fraction("maintenance-status", index)
        status = (
            "completed"
            if status_value < 0.62
            else "scheduled"
            if status_value < 0.85
            else "in_progress"
            if status_value < 0.95
            else "cancelled"
        )
        maintenance_rows.append(
            {
                "maintenance_order_id": f"MNT-{index:05d}",
                "order_number": f"MNT-{index:05d}",
                "maintenance_type": MAINTENANCE_TYPES[
                    _index(len(MAINTENANCE_TYPES), "maintenance-type", index)
                ],
                "status": status,
                "scheduled_start": _iso_timestamp(scheduled_start),
                "completed_at": (
                    _iso_timestamp(scheduled_start + timedelta(hours=4))
                    if status == "completed"
                    else ""
                ),
                "maintenance_window": {
                    "start": _iso_date(scheduled_start),
                    "end": _iso_date(scheduled_start + timedelta(days=1)),
                },
                "notes": "按 PM 计划执行" if index % 3 else "振动值偏高，需复检",
                "machine_id": f"MCH-{machine_index:05d}",
                "technician_id": _pick_employee(pools, "maintenance", "maintenance-tech", index),
            }
        )
    count = _write_csv(
        root / source / "maintenance_order.csv",
        maintenance_columns,
        maintenance_rows,
    )
    tables[source].append(
        TableInfo(
            "maintenance_order",
            "maintenance_order.csv",
            count,
            "maintenance_order_id",
            maintenance_columns,
        )
    )


def _generate_crm(
    root: Path,
    tables: dict[str, list[TableInfo]],
    pools: dict[str, tuple[str, ...]],
) -> None:
    source = "crm"

    customer_columns = (
        "customer_id",
        "customer_number",
        "name",
        "segment",
        "country",
        "status",
        "updated_at",
    )
    customer_rows = [
        {
            "customer_id": _customer_id(index),
            "customer_number": f"C-{index:05d}",
            "name": _customer_name(index),
            "segment": ("enterprise", "mid_market", "smb")[_index(3, "customer-segment", index)],
            "country": "CN",
            "status": "active" if index <= 285 else "inactive",
            "updated_at": _iso_timestamp(
                ANCHOR
                - timedelta(days=_int_between(30, 1_500, "customer-age", index))
                + timedelta(days=_int_between(1, 300, "customer-update", index))
            ),
        }
        for index in range(1, 301)
    ]
    count = _write_csv(root / source / "customer.csv", customer_columns, customer_rows)
    tables[source].append(
        TableInfo("customer", "customer.csv", count, "customer_id", customer_columns)
    )

    opportunity_columns = (
        "opportunity_id",
        "opportunity_number",
        "name",
        "stage",
        "amount",
        "probability",
        "expected_close_date",
        "customer_id",
    )
    opportunity_rows: list[dict[str, Any]] = []
    for index in range(1, 401):
        stage = ("prospecting", "qualification", "proposal", "negotiation", "won", "lost")[
            _index(6, "opportunity-stage", index)
        ]
        opportunity_rows.append(
            {
                "opportunity_id": f"OPP-{index:05d}",
                "opportunity_number": f"OPP-{index:05d}",
                "name": f"{_customer_name(_index(300, 'opp-customer', index) + 1)}自动化升级项目",
                "stage": stage,
                "amount": _money(_int_between(100_000, 8_000_000, "opp-amount", index)),
                "probability": round(_int_between(10, 95, "opp-probability", index) / 100, 2),
                "expected_close_date": _iso_date(
                    _timestamp("opp-close", index) + timedelta(days=30)
                ),
                "customer_id": _customer_id(_index(300, "opp-customer", index) + 1),
            }
        )
    count = _write_csv(
        root / source / "opportunity.csv",
        opportunity_columns,
        opportunity_rows,
    )
    tables[source].append(
        TableInfo(
            "opportunity",
            "opportunity.csv",
            count,
            "opportunity_id",
            opportunity_columns,
        )
    )

    asset_columns = (
        "installed_asset_id",
        "asset_tag",
        "serial_number",
        "name",
        "status",
        "installed_at",
        "warranty_end_date",
        "customer_id",
        "product_id",
    )
    asset_rows: list[dict[str, Any]] = []
    for index in range(1, 501):
        customer_index = ((index - 1) % 300) + 1
        product_index = _index(50, "asset-product", index) + 1
        installed_at = ANCHOR - timedelta(days=_int_between(30, 1_200, "asset-install", index))
        asset_rows.append(
            {
                "installed_asset_id": f"AST-{index:05d}",
                "asset_tag": f"AST-{index:05d}",
                "serial_number": f"SN-{index:06d}",
                "name": f"{_product_name(product_index)}-现场设备",
                "status": ("operational", "degraded", "down", "decommissioned")[
                    _index(4, "asset-status", index)
                ],
                "installed_at": _iso_date(installed_at),
                "warranty_end_date": _iso_date(installed_at + timedelta(days=730)),
                "customer_id": _customer_id(customer_index),
                "product_id": _product_id(product_index),
            }
        )
    count = _write_csv(
        root / source / "installed_asset.csv",
        asset_columns,
        asset_rows,
    )
    tables[source].append(
        TableInfo(
            "installed_asset",
            "installed_asset.csv",
            count,
            "installed_asset_id",
            asset_columns,
        )
    )

    ticket_columns = (
        "service_ticket_id",
        "ticket_number",
        "subject",
        "priority",
        "status",
        "opened_at",
        "resolved_at",
        "resolution_notes",
        "customer_id",
        "installed_asset_id",
        "assignee_id",
        "created_at",
        "updated_at",
    )
    ticket_rows: list[dict[str, Any]] = []
    for index in range(1, 1_201):
        asset_index = 1 if index == 1 else _index(500, "ticket-asset", index) + 1
        customer_index = ((asset_index - 1) % 300) + 1
        opened_at = _timestamp("ticket-opened", index)
        status = (
            "open"
            if index == 1
            else ("open", "in_progress", "resolved", "closed", "cancelled")[
                _index(5, "ticket-status", index)
            ]
        )
        resolved_at = (
            _iso_timestamp(_after(opened_at, "ticket-resolved", index, max_hours=240))
            if status in {"resolved", "closed"}
            else ""
        )
        ticket_rows.append(
            {
                "service_ticket_id": f"TKT-{index:05d}",
                "ticket_number": f"TKT-{index:05d}",
                "subject": f"{_product_name(_index(50, 'ticket-product', index) + 1)}运行异常",
                "priority": ("low", "medium", "high", "urgent")[
                    _index(4, "ticket-priority", index)
                ],
                "status": status,
                "opened_at": _iso_timestamp(opened_at),
                "resolved_at": resolved_at,
                "resolution_notes": "更换传感器并完成校准" if resolved_at else "",
                "customer_id": _customer_id(customer_index),
                "installed_asset_id": f"AST-{asset_index:05d}",
                "assignee_id": _pick_employee(pools, "service", "ticket-assignee", index),
                "created_at": _iso_timestamp(opened_at),
                "updated_at": _iso_timestamp(
                    opened_at + timedelta(hours=_int_between(1, 240, "ticket-update", index))
                ),
            }
        )
    count = _write_csv(
        root / source / "service_ticket.csv",
        ticket_columns,
        ticket_rows,
    )
    tables[source].append(
        TableInfo(
            "service_ticket",
            "service_ticket.csv",
            count,
            "service_ticket_id",
            ticket_columns,
        )
    )


def generate_manufacturing_demo(
    output_dir: Path | str = DEFAULT_OUTPUT,
    *,
    seed: int = DEMO_SEED,
    clean: bool = False,
) -> DemoDataManifest:
    """Generate the four simulated source trees and return their manifest."""

    if seed != DEMO_SEED:
        raise ValueError("the manufacturing demo uses a fixed seed so object IDs stay stable")
    root = Path(output_dir)
    if clean and root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True, exist_ok=True)
    for source in SOURCE_NAMES:
        (root / source).mkdir(parents=True, exist_ok=True)

    tables: dict[str, list[TableInfo]] = {source: [] for source in SOURCE_NAMES}
    employees, _shifts, pools = _generate_hrm(root, tables)
    production_orders = _generate_erp(root, tables, employees, pools)
    _generate_mes(root, tables, production_orders, pools)
    _generate_crm(root, tables, pools)

    manifest = _manifest(root, seed, tables)
    payload = json.dumps(
        manifest.to_dict(),
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    )
    (root / "manifest.json").write_text(payload + "\n", encoding="utf-8")
    return manifest


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"target directory (default: {DEFAULT_OUTPUT})",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="remove the target directory before generating",
    )
    args = parser.parse_args(argv)

    manifest = generate_manufacturing_demo(args.output, clean=args.clean)
    print(f"generated {manifest.output_dir} (seed={manifest.seed})")
    for source in manifest.sources:
        rows = sum(table.rows for table in source.tables)
        print(f"  {source.name}: {len(source.tables)} tables, {rows} rows ({source.display_name})")
    trace = manifest.trace
    print(
        "  trace: "
        f"{trace.sales_order_id} -> {trace.production_order_id} -> "
        f"{trace.work_order_id} -> {trace.machine_id} -> {trace.batch_id} -> "
        f"{trace.quality_inspection_id} -> {trace.defect_id} -> "
        f"{trace.employee_id} -> {trace.certification_id}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
