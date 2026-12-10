"""Render deployment compatibility regression tests."""

import os
from pathlib import Path
from fastapi.testclient import TestClient
import pytest

from app.core.config import Settings, get_settings, normalize_database_url
from app.main import create_app


REPO_ROOT = Path(__file__).resolve().parents[2]


def test_normalize_postgres_scheme_for_render():
    assert (
        normalize_database_url("postgres://user:pass@dpg-host:5432/medguard")
        == "postgresql://user:pass@dpg-host:5432/medguard"
    )
    assert (
        normalize_database_url("postgresql://user:pass@dpg-host:5432/medguard")
        == "postgresql://user:pass@dpg-host:5432/medguard"
    )
    cfg = Settings(database_url="postgres://user:pass@host:5432/db")
    assert cfg.database_url == "postgresql://user:pass@host:5432/db"
    assert not cfg.is_sqlite


def test_production_env_rejects_sqlite_database():
    keys = ("MEDGUARD_ENV", "MEDGUARD_SECRET_KEY", "MEDGUARD_DATABASE_URL")
    prev = {k: os.environ.get(k) for k in keys}
    try:
        os.environ["MEDGUARD_ENV"] = "production"
        os.environ["MEDGUARD_SECRET_KEY"] = "strong-production-secret-at-least-32-chars"
        os.environ["MEDGUARD_DATABASE_URL"] = "sqlite:///./medguard_dev.db"
        get_settings.cache_clear()
        with pytest.raises(RuntimeError, match="SQLite cannot be used"):
            create_app()
    finally:
        for k, v in prev.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        get_settings.cache_clear()


def test_cors_normalizes_trailing_slash_and_regex_allows_render_static_origin():
    keys = ("MEDGUARD_ENV", "MEDGUARD_SECRET_KEY", "MEDGUARD_DATABASE_URL", "MEDGUARD_CORS_ORIGINS", "MEDGUARD_CORS_ORIGIN_REGEX")
    prev = {k: os.environ.get(k) for k in keys}
    try:
        os.environ["MEDGUARD_ENV"] = "production"
        os.environ["MEDGUARD_SECRET_KEY"] = "strong-production-secret-at-least-32-chars"
        os.environ["MEDGUARD_DATABASE_URL"] = "postgres://user:pass@localhost:5432/medguard"
        os.environ["MEDGUARD_CORS_ORIGINS"] = "https://custom-demo.example.com/"
        os.environ["MEDGUARD_CORS_ORIGIN_REGEX"] = r"^https://medguard-web(-[a-z0-9]+)?\.onrender\.com$"
        get_settings.cache_clear()

        settings = get_settings()
        assert settings.cors_origin_list == ["https://custom-demo.example.com"]

        app = create_app()
        client = TestClient(app)
        resp = client.options(
            "/api/v1/auth/login",
            headers={
                "Origin": "https://medguard-web-ab12.onrender.com",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert resp.status_code == 200
        assert resp.headers.get("access-control-allow-origin") == "https://medguard-web-ab12.onrender.com"

        disallowed = client.options(
            "/api/v1/auth/login",
            headers={
                "Origin": "https://evil-app.onrender.com",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert "access-control-allow-origin" not in disallowed.headers
    finally:
        for k, v in prev.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        get_settings.cache_clear()


def test_render_yaml_and_client_contracts():
    render_yaml = (REPO_ROOT / "render.yaml").read_text(encoding="utf-8")
    assert "medguard-db" in render_yaml
    assert "medguard-api" in render_yaml
    assert "medguard-web" in render_yaml
    assert "healthCheckPath: /health" in render_yaml
    assert "alembic upgrade head && python scripts/seed.py" in render_yaml
    assert "generateValue: true" in render_yaml
    assert "VITE_API_BASE_URL" in render_yaml
    assert "destination: /index.html" in render_yaml
    assert "sqlite" not in render_yaml.lower()
    assert "MedGuard#Demo" not in render_yaml

    client_ts = (REPO_ROOT / "frontend" / "src" / "api" / "client.ts").read_text(encoding="utf-8")
    assert "VITE_API_BASE_URL" in client_ts
    assert ".replace(/\\/+$/, '')" in client_ts
