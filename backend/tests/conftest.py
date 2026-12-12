"""Test configuration. Uses an isolated database (sgos_test); fixtures never touch the app database."""

import os

os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://sgos:sgos_local_dev@localhost:5432/sgos_test"
)
os.environ.setdefault("APP_SECRET_KEY", "test-secret-key-that-is-long-enough-1234567890")
os.environ.setdefault("APP_ENCRYPTION_KEY", "ZmDfcTF7_60GrrY167zsiPd67pEvs0aGOv2oasOM1Pg=")
os.environ["ALLOW_OPEN_REGISTRATION"] = "false"
# Rate limits are exercised by their own test (which sets them); off by default so tests are not order-dependent.
os.environ.setdefault("RATE_LIMIT_WRITES_PER_MINUTE", "0")
os.environ.setdefault("RATE_LIMIT_EXPENSIVE_PER_MINUTE", "0")
assert "sgos_test" in os.environ["DATABASE_URL"] or os.environ.get("ALLOW_NON_TEST_DB") == "1", (
    "Refusing to run tests against a non-test database"
)

import pytest  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from alembic import command  # noqa: E402
from app.api.routers.auth import login_limiter  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import get_engine  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _migrate():
    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(os.path.dirname(__file__), "..", "alembic"))
    cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    yield


@pytest.fixture(autouse=True)
def _clean():
    tables = ", ".join(t.name for t in reversed(Base.metadata.sorted_tables))
    with get_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    login_limiter.reset()
    yield


class Client(TestClient):
    def request(self, method, url, **kw):
        headers = kw.pop("headers", None) or {}
        headers.setdefault("x-requested-with", "sgos")
        return super().request(method, url, headers=headers, **kw)


@pytest.fixture
def client() -> Client:
    return Client(app)


PASSWORD = "correct-horse-battery"


def register(client, email="lead@example.com", workspace="Test Workspace"):
    r = client.post("/api/auth/register", json={
        "email": email, "password": PASSWORD, "full_name": "Test Lead", "workspace_name": workspace})
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def owner(client):
    return register(client)
