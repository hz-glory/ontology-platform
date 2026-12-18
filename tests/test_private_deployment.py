"""Private-deployment manifest rendering and HA baseline checks."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
_SCRIPT = REPO_ROOT / "scripts" / "render_private_deployment.py"
_spec = importlib.util.spec_from_file_location("render_private_deployment", _SCRIPT)
assert _spec is not None and _spec.loader is not None
driver: ModuleType = importlib.util.module_from_spec(_spec)
sys.modules["render_private_deployment"] = driver
_spec.loader.exec_module(driver)

DEFAULT_VALUES = Path(__file__).resolve().parents[1] / "deploy" / "private" / "values.yaml"
REPO_ROOT = Path(__file__).resolve().parents[1]

load_values = driver.load_values
render = driver.render
write_manifests = driver.write_manifests


def _docs() -> dict[str, list[dict]]:
    return render(load_values(DEFAULT_VALUES))


def test_all_core_manifests_are_rendered() -> None:
    docs = _docs()
    kinds = {item["kind"] for items in docs.values() for item in items}
    assert {"Namespace", "ServiceAccount", "ConfigMap", "Job", "Deployment", "Service"} <= kinds
    assert "PodDisruptionBudget" in kinds
    assert "HorizontalPodAutoscaler" in kinds
    assert "Ingress" in kinds
    assert "CronJob" in kinds


def test_workloads_are_ha_and_rolling() -> None:
    docs = _docs()
    deployments = {item["metadata"]["name"]: item for item in docs["10-workloads"]}
    assert len(deployments) == 4
    for name, deployment in deployments.items():
        assert deployment["spec"]["replicas"] >= 2, name
        assert deployment["spec"]["strategy"]["type"] == "RollingUpdate"
        assert deployment["spec"]["strategy"]["rollingUpdate"]["maxUnavailable"] == 0
        container = deployment["spec"]["template"]["spec"]["containers"][0]
        assert container["securityContext"]["runAsNonRoot"] is True
        assert "resources" in container
        if name in {"odp-api", "odp-mcp", "odp-web"}:
            assert "readinessProbe" in container and "livenessProbe" in container


def test_region_is_rendered_into_env_labels_and_annotations(tmp_path: Path) -> None:
    values = load_values(DEFAULT_VALUES)
    values["region"] = "cn-hangzhou"
    docs = render(values)
    deployment = docs["10-workloads"][0]
    assert deployment["metadata"]["annotations"]["odp.core/data-region"] == "cn-hangzhou"
    assert deployment["metadata"]["labels"]["odp.core/region"] == "cn-hangzhou"
    env = {
        item["name"]: item
        for item in deployment["spec"]["template"]["spec"]["containers"][0]["env"]
    }
    assert env["ODP_DATA_REGION"]["value"] == "cn-hangzhou"

    values["region"] = "Bad Region"
    path = tmp_path / "values.yaml"
    path.write_text(yaml.safe_dump(values), encoding="utf-8")
    try:
        load_values(path)
    except ValueError:
        pass
    else:
        raise AssertionError("invalid region must be rejected")


def test_migration_job_and_ingress_and_secrets() -> None:
    docs = _docs()
    migration = docs["02-migrate"][0]
    assert migration["metadata"]["annotations"]["odp.core/phase"] == "pre-upgrade"
    env = {
        item["name"]: item
        for item in migration["spec"]["template"]["spec"]["containers"][0]["env"]
    }
    assert "secretKeyRef" in env["DATABASE_URL"]["valueFrom"]
    ingress = docs["30-ingress"][0]
    paths = {p["path"] for p in ingress["spec"]["rules"][0]["http"]["paths"]}
    assert {"/api", "/mcp", "/"} <= paths


def test_rendered_yaml_is_parseable(tmp_path: Path) -> None:
    files = write_manifests(_docs(), tmp_path)
    assert len(files) >= 6
    for path in files:
        docs = list(yaml.safe_load_all(path.read_text()))
        assert docs and all(isinstance(item, dict) for item in docs)


def test_cli_render_matches_module(tmp_path: Path) -> None:
    out = tmp_path / "cli"
    completed = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "scripts" / "render_private_deployment.py"),
            "--out",
            str(out),
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "10-workloads.yaml" in completed.stdout
    assert (out / "10-workloads.yaml").exists()
