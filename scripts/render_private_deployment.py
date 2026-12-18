#!/usr/bin/env python3
"""Render deterministic private-deployment Kubernetes manifests from values.

No Helm dependency: the rendered YAML is plain, reviewable, and can be
applied with kubectl. Workload replicas, probes, rolling updates, PDBs and
HPAs encode the single-customer HA baseline (PRD §11.10 Phase B).
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_VALUES = REPO_ROOT / "deploy" / "private" / "values.yaml"
DEFAULT_OUT = REPO_ROOT / "deploy" / "generated"

MIGRATION_PHASE = "pre-upgrade"


def load_values(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text())
    if not isinstance(data, dict):
        raise ValueError("values must be a mapping")
    region = data.get("region", "")
    if not isinstance(region, str) or (region and not re.fullmatch(r"[a-z][a-z0-9-]{0,62}", region)):
        raise ValueError("region must be an empty string or a lowercase slug")
    return data


def region_of(values: dict[str, Any]) -> str:
    return str(values.get("region") or "")


def labels(values: dict[str, Any], component: str) -> dict[str, str]:
    result = {
        "app.kubernetes.io/name": "odp-core",
        "app.kubernetes.io/instance": str(values["release"]),
        "app.kubernetes.io/component": component,
        "app.kubernetes.io/managed-by": "odp-private-deployment",
    }
    if region_of(values):
        result["odp.core/region"] = region_of(values)
    return result


def _env(values: dict[str, Any], component: str) -> list[dict[str, Any]]:
    settings = values["settings"]
    common: list[dict[str, Any]] = [
        {"name": "APP_ENV", "value": "production"},
        *([{"name": "ODP_DATA_REGION", "value": region_of(values)}] if region_of(values) else []),
        {"name": "AUTH_MODE", "value": str(values["auth"]["mode"])},
        {"name": "LOG_LEVEL", "value": str(values["observability"]["logLevel"])},
        {"name": "SERVICE_NAME", "value": f"{values['observability']['serviceNamePrefix']}-{component}"},
        {"name": "PUBLIC_API_URL", "value": str(settings["publicApiUrl"])},
        {"name": "PUBLIC_WEB_URL", "value": str(settings["publicWebUrl"])},
        {"name": "MCP_PUBLIC_URL", "value": str(settings["mcpPublicUrl"])},
        {"name": "WORKER_POLL_INTERVAL", "value": str(settings["workerPollInterval"])},
        {"name": "WORKER_MAX_ATTEMPTS", "value": str(settings["workerMaxAttempts"])},
        {"name": "SYNC_SCHEDULE_INTERVAL", "value": str(settings["syncScheduleInterval"])},
        {"name": "IMPORT_STORAGE_DIR", "value": str(settings["importStorageDir"])},
    ]
    if component in {"api", "worker", "mcp"}:
        common.append(
            {
                "name": "DATABASE_URL",
                "valueFrom": {
                    "secretKeyRef": {
                        "name": values["database"]["secretName"],
                        "key": values["database"]["secretKey"],
                    }
                },
            }
        )
    if component == "api":
        common.append(
            {
                "name": "SECRET_KEY",
                "valueFrom": {
                    "secretKeyRef": {
                        "name": values["auth"]["secretName"],
                        "key": values["auth"]["secretKey"],
                    }
                },
            }
        )
    return common


def _probe(path: str, port: int) -> dict[str, Any]:
    return {
        "httpGet": {"path": path, "port": port},
        "initialDelaySeconds": 10,
        "periodSeconds": 10,
        "timeoutSeconds": 5,
        "failureThreshold": 6,
    }


def _container(values: dict[str, Any], component: str) -> dict[str, Any]:
    image_key = "web" if component == "web" else "python"
    spec: dict[str, Any] = {
        "name": component,
        "image": str(values["image"][image_key]),
        "imagePullPolicy": str(values["image"]["pullPolicy"]),
        "env": _env(values, component),
        "resources": values["resources"][component],
        "securityContext": {"runAsNonRoot": True, "allowPrivilegeEscalation": False},
    }
    if component == "api":
        spec["command"] = ["uvicorn", "odp_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
        spec["ports"] = [{"name": "http", "containerPort": 8000}]
        spec["readinessProbe"] = _probe("/healthz", 8000)
        spec["livenessProbe"] = _probe("/healthz", 8000)
    elif component == "mcp":
        spec["command"] = ["uvicorn", "odp_mcp.main:app", "--host", "0.0.0.0", "--port", "8001"]
        spec["ports"] = [{"name": "http", "containerPort": 8001}]
        spec["readinessProbe"] = _probe("/healthz", 8001)
        spec["livenessProbe"] = _probe("/healthz", 8001)
    elif component == "worker":
        spec["command"] = ["python", "-m", "odp_worker"]
    else:
        spec["ports"] = [{"name": "http", "containerPort": 3000}]
        spec["readinessProbe"] = _probe("/healthz", 3000)
        spec["livenessProbe"] = _probe("/healthz", 3000)
    if component in {"api", "worker"}:
        spec["volumeMounts"] = [
            {"name": "imports", "mountPath": str(values["settings"]["importStorageDir"])}
        ]
    return spec


def _deployment(values: dict[str, Any], component: str) -> dict[str, Any]:
    pod_labels = labels(values, component)
    spec: dict[str, Any] = {
        "replicas": int(values["replicaCount"][component]),
        "strategy": {"type": "RollingUpdate", "rollingUpdate": {"maxSurge": 1, "maxUnavailable": 0}},
        "selector": {"matchLabels": pod_labels},
        "template": {
            "metadata": {"labels": pod_labels},
            "spec": {
                "serviceAccountName": "odp-core",
                "containers": [_container(values, component)],
                "terminationGracePeriodSeconds": 60,
                "topologySpreadConstraints": [
                    {
                        "maxSkew": 1,
                        "topologyKey": "kubernetes.io/hostname",
                        "whenUnsatisfiable": "ScheduleAnyway",
                        "labelSelector": {"matchLabels": pod_labels},
                    }
                ],
            },
        },
    }
    if component in {"api", "worker"}:
        spec["template"]["spec"]["volumes"] = [
            {
                "name": "imports",
                "persistentVolumeClaim": {"claimName": values["storage"]["importClaimName"]},
            }
        ]
    metadata: dict[str, Any] = {
        "name": f"odp-{component}",
        "namespace": values["namespace"],
        "labels": pod_labels,
    }
    if region_of(values):
        metadata["annotations"] = {"odp.core/data-region": region_of(values)}
    return {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": metadata,
        "spec": spec,
    }


def render(values: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    ns = str(values["namespace"])
    base_labels = labels(values, "system")
    config = {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": "odp-core-config", "namespace": ns, "labels": base_labels},
        "data": {"DEPLOYMENT_MODE": "private", "RELEASE": str(values["release"])},
    }
    sa = {
        "apiVersion": "v1",
        "kind": "ServiceAccount",
        "metadata": {"name": "odp-core", "namespace": ns, "labels": base_labels},
    }
    migration = {
        "apiVersion": "batch/v1",
        "kind": "Job",
        "metadata": {
            "name": "odp-migrate",
            "namespace": ns,
            "labels": labels(values, "migrate"),
            "annotations": {"odp.core/phase": MIGRATION_PHASE},
        },
        "spec": {
            "backoffLimit": 3,
            "template": {
                "metadata": {"labels": labels(values, "migrate")},
                "spec": {
                    "serviceAccountName": "odp-core",
                    "restartPolicy": "Never",
                    "containers": [
                        {
                            "name": "migrate",
                            "image": str(values["image"]["python"]),
                            "imagePullPolicy": str(values["image"]["pullPolicy"]),
                            "command": list(values["database"]["migrateCommand"]),
                            "env": _env(values, "worker"),
                        }
                    ],
                },
            },
        },
    }
    services = []
    for component, port in (("api", 8000), ("mcp", 8001), ("web", 3000)):
        services.append(
            {
                "apiVersion": "v1",
                "kind": "Service",
                "metadata": {"name": f"odp-{component}", "namespace": ns, "labels": labels(values, component)},
                "spec": {
                    "type": "ClusterIP",
                    "selector": labels(values, component),
                    "ports": [{"name": "http", "port": port, "targetPort": port}],
                },
            }
        )
    docs: dict[str, list[dict[str, Any]]] = {
        "00-namespace": [
            {"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": ns, "labels": base_labels}}
        ],
        "01-config": [sa, config],
        "02-migrate": [migration],
        "10-workloads": [_deployment(values, c) for c in ("api", "worker", "mcp", "web")],
    }
    if values.get("backup", {}).get("enabled"):
        backup_env = _env(values, "worker") + [
            {"name": "ODP_BACKUP_DIR", "value": "/var/backups"},
            {
                "name": "ODP_STORAGE_DIR",
                "value": str(values["settings"]["importStorageDir"]),
            },
        ]
        docs["03-backup"] = [
            {
                "apiVersion": "batch/v1",
                "kind": "CronJob",
                "metadata": {
                    "name": "odp-backup",
                    "namespace": ns,
                    "labels": labels(values, "backup"),
                },
                "spec": {
                    "schedule": str(values["backup"]["schedule"]),
                    "concurrencyPolicy": "Forbid",
                    "successfulJobsHistoryLimit": 3,
                    "failedJobsHistoryLimit": 3,
                    "jobTemplate": {
                        "spec": {
                            "backoffLimit": 2,
                            "template": {
                                "metadata": {"labels": labels(values, "backup")},
                                "spec": {
                                    "serviceAccountName": "odp-core",
                                    "restartPolicy": "Never",
                                    "containers": [
                                        {
                                            "name": "backup",
                                            "image": str(values["image"]["python"]),
                                            "imagePullPolicy": str(values["image"]["pullPolicy"]),
                                            "command": ["python", "scripts/backup.py"],
                                            "env": backup_env,
                                            "volumeMounts": [
                                                {
                                                    "name": "imports",
                                                    "mountPath": str(values["settings"]["importStorageDir"]),
                                                },
                                                {"name": "backups", "mountPath": "/var/backups"},
                                            ],
                                        }
                                    ],
                                    "volumes": [
                                        {
                                            "name": "imports",
                                            "persistentVolumeClaim": {
                                                "claimName": values["storage"]["importClaimName"]
                                            },
                                        },
                                        {
                                            "name": "backups",
                                            "persistentVolumeClaim": {
                                                "claimName": values["storage"]["backupClaimName"]
                                            },
                                        },
                                    ],
                                },
                            },
                        },
                    },
                },
            }
        ]
    docs["20-services"] = services
    if values.get("podDisruptionBudget", {}).get("enabled"):
        pdbs = []
        for component in ("api", "mcp", "web"):
            pdbs.append(
                {
                    "apiVersion": "policy/v1",
                    "kind": "PodDisruptionBudget",
                    "metadata": {"name": f"odp-{component}-pdb", "namespace": ns, "labels": labels(values, component)},
                    "spec": {
                        "minAvailable": int(values["podDisruptionBudget"]["minAvailable"]),
                        "selector": {"matchLabels": labels(values, component)},
                    },
                }
            )
        docs["21-pdb"] = pdbs
    if values.get("autoscaling", {}).get("enabled"):
        hpas = []
        for component in ("api", "web"):
            hpas.append(
                {
                    "apiVersion": "autoscaling/v2",
                    "kind": "HorizontalPodAutoscaler",
                    "metadata": {"name": f"odp-{component}-hpa", "namespace": ns, "labels": labels(values, component)},
                    "spec": {
                        "scaleTargetRef": {"apiVersion": "apps/v1", "kind": "Deployment", "name": f"odp-{component}"},
                        "minReplicas": int(values["autoscaling"]["minReplicas"]),
                        "maxReplicas": int(values["autoscaling"]["maxReplicas"]),
                        "metrics": [
                            {
                                "type": "Resource",
                                "resource": {
                                    "name": "cpu",
                                    "target": {"type": "Utilization", "averageUtilization": int(values["autoscaling"]["targetCPUUtilization"])},
                                },
                            }
                        ],
                    },
                }
            )
        docs["22-hpa"] = hpas
    if values.get("ingress", {}).get("enabled"):
        docs["30-ingress"] = [
            {
                "apiVersion": "networking.k8s.io/v1",
                "kind": "Ingress",
                "metadata": {"name": "odp-ingress", "namespace": ns, "labels": base_labels},
                "spec": {
                    "ingressClassName": str(values["ingress"]["className"]),
                    "tls": [{"hosts": [str(values["ingress"]["host"])], "secretName": values["ingress"]["tlsSecretName"]}],
                    "rules": [
                        {
                            "host": str(values["ingress"]["host"]),
                            "http": {
                                "paths": [
                                    {"path": "/api", "pathType": "Prefix", "backend": {"service": {"name": "odp-api", "port": {"number": 8000}}}},
                                    {"path": "/mcp", "pathType": "Prefix", "backend": {"service": {"name": "odp-mcp", "port": {"number": 8001}}}},
                                    {"path": "/", "pathType": "Prefix", "backend": {"service": {"name": "odp-web", "port": {"number": 3000}}}},
                                ]
                            },
                        }
                    ],
                },
            }
        ]
    return docs


def write_manifests(docs: dict[str, list[dict[str, Any]]], out: Path) -> list[Path]:
    out.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name, items in docs.items():
        path = out / f"{name}.yaml"
        path.write_text(
            yaml.safe_dump_all(items, sort_keys=False, allow_unicode=True),
            encoding="utf-8",
        )
        written.append(path)
    return written


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--values", type=Path, default=DEFAULT_VALUES)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    values = load_values(args.values)
    files = write_manifests(render(values), args.out)
    for path in files:
        try:
            print(path.relative_to(REPO_ROOT))
        except ValueError:
            print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
