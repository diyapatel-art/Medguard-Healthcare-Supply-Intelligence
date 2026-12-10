"""Pytest fixtures for isolated database and FastAPI TestClient testing."""

import os
import sys
from pathlib import Path
from typing import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Configure isolated test environment before importing app settings
os.environ["MEDGUARD_ENV"] = "test"
os.environ["MEDGUARD_RATE_LIMIT_ENABLED"] = "false"
os.environ["MEDGUARD_SECRET_KEY"] = "test-secret-key-at-least-32-chars-long-for-jwt"

from app.core.config import get_settings
from app.core.database import build_engine, get_db
from app.main import create_app
from app.models import Base
from app.services.seed_service import DEFAULT_DEMO_PASSWORD, seed_synthetic_network


@pytest.fixture()
def db_session(tmp_path: Path) -> Generator[Session, None, None]:
    """Create a fresh database per test (SQLite default, or PostgreSQL when MEDGUARD_TEST_DATABASE_URL is set)."""
    pg_url = os.environ.get("MEDGUARD_TEST_DATABASE_URL")
    if pg_url:
        engine = build_engine(pg_url)
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
    else:
        db_file = tmp_path / "test_medguard.db"
        db_url = f"sqlite:///{db_file.as_posix()}"
        engine = build_engine(db_url)
        Base.metadata.create_all(bind=engine)

    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, class_=Session)
    session = TestingSessionLocal()
    try:
        seed_synthetic_network(session)
        yield session
    finally:
        session.close()
        engine.dispose()


@pytest.fixture()
def client(db_session: Session) -> Generator[TestClient, None, None]:
    """FastAPI TestClient wired to the isolated test DB session."""
    get_settings.cache_clear()
    app = create_app()

    def _override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def login_and_get_headers(client: TestClient, email: str, password: str = DEFAULT_DEMO_PASSWORD) -> dict[str, str]:
    resp = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}
