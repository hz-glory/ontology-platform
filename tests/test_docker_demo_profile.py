"""Static checks for the Docker demo profile (no Docker CLI required)."""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
COMPOSE = REPO_ROOT / "docker-compose.yml"
PYTHON_DOCKERFILE = REPO_ROOT / "infra" / "docker" / "python.Dockerfile"


def _services() -> dict:
    import yaml

    document = yaml.safe_load(COMPOSE.read_text())
    assert isinstance(document, dict)
    return document["services"]


def test_demo_seed_is_demo_profile_one_shot() -> None:
    services = _services()
    service = services["demo-seed"]
    assert service["profiles"] == ["demo"]
    assert service["restart"] == "no"
    commands = service["command"]
    assert commands[0] == "sh"
    joined = " ".join(commands)
    assert "scripts/seed.py" in joined
    assert "scripts/demo_seed.py" in joined
    assert "scripts/demo_reindex.py" in joined
    assert "migrate" in service["depends_on"]


def test_core_services_have_no_forced_profile() -> None:
    """`docker compose up` alone keeps the original platform behavior."""

    services = _services()
    for name in ("postgres", "migrate", "api", "worker", "mcp", "web"):
        assert "profiles" not in services.get(name, {}), f"{name} must always start"


def test_python_dockerfile_ships_scripts_and_writable_demo_data() -> None:
    content = PYTHON_DOCKERFILE.read_text()
    assert "COPY scripts ./scripts" in content
    assert "COPY --from=builder /app/scripts ./scripts" in content
    assert "/app/demo-data" in content


def test_compose_still_defines_expected_surface() -> None:
    services = _services()
    assert set(services) == {
        "postgres",
        "minio",
        "mailhog",
        "migrate",
        "api",
        "worker",
        "mcp",
        "web",
        "demo-seed",
    }
    volumes = set(services["postgres"]["volumes"])
    assert any("odp-postgres" in volume for volume in volumes)
