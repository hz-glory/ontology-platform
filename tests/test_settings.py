from __future__ import annotations

from odp_core.settings import Settings


def test_cors_origins_accept_comma_separated_values() -> None:
    settings = Settings(
        database_url="postgresql+psycopg://odp:odp@localhost:5432/odp",
        cors_origins="http://localhost:3000,https://app.example.com",
    )

    assert settings.cors_origins == [
        "http://localhost:3000",
        "https://app.example.com",
    ]
