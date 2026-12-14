"""Monitoring assets: alert rules, dashboard and runbook coverage."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from odp_api.middleware.rate_limit import Metrics

ROOT = Path(__file__).resolve().parents[1]


def test_http_metrics_expose_prometheus_counters() -> None:
    metrics = Metrics(requests=12, rate_limited=2, by_status={"200": 10, "500": 2})
    text = metrics.prometheus()
    assert "odp_http_requests_total 12" in text
    assert "odp_http_rate_limited_total 2" in text
    assert 'odp_http_responses_total{status="500"} 2' in text


def test_alert_rules_cover_operational_scenarios() -> None:
    data = yaml.safe_load((ROOT / "deploy" / "alerts.yml").read_text())
    rules = [rule for group in data["groups"] for rule in group["rules"]]
    alerts = {rule["alert"] for rule in rules if "alert" in rule}
    records = {rule["record"] for rule in rules if "record" in rule}
    assert {
        "OdpHighErrorRate",
        "OdpSloAvailabilityBurn",
        "OdpOutboxDeadLetters",
        "OdpOutboxBacklog",
        "OdpApprovalBacklog",
        "OdpFailedActions",
        "OdpWorkerStalled",
        "OdpSemanticIndexLag",
    } <= alerts
    assert "odp:slo:availability_5m" in records
    assert all("annotations" in rule for rule in rules if "alert" in rule)


def test_grafana_dashboard_parses_and_uses_metrics() -> None:
    dashboard = json.loads((ROOT / "deploy" / "grafana" / "odp-core.json").read_text())
    assert dashboard["uid"] == "odp-core-ops"
    assert len(dashboard["panels"]) >= 4
    exprs = " ".join(
        target["expr"] for panel in dashboard["panels"] for target in panel["targets"]
    )
    assert "odp:slo:availability_5m" in exprs
    assert "odp_outbox_dead_total" in exprs


def test_runbook_covers_ten_scenarios() -> None:
    text = (ROOT / "docs" / "runbook.md").read_text()
    headings = [line for line in text.splitlines() if line.startswith("## ")]
    assert len(headings) == 12  # 10 incidents + capacity/soak + upgrade/rollback
    assert all("症状" in section and "处理" in section for section in text.split("## ")[1:])
