"""Shared fixtures. Automated tests never touch the database in DATABASE_URL."""

import os
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from sqlalchemy.engine import make_url

from app.core.config import Settings

ROOT = Path(__file__).resolve().parents[1]
# A name that can never resolve: without a test database, nothing can be reached.
_NOWHERE = "postgresql://test-database-not-configured.invalid/none"


def _target(url: str) -> tuple:
    parsed = make_url(url)
    # Neon's pooled and direct host names are the same database.
    return (parsed.host or "").replace("-pooler", ""), parsed.port, parsed.database


def _test_database_url() -> str:
    """TEST_DATABASE_URL, only if it is clearly a different database."""
    real = Settings().database_url.get_secret_value().strip()
    test = Settings().test_database_url.get_secret_value().strip()
    if not test or (real and _target(real) == _target(test)):
        return ""
    return test


TEST_DATABASE_URL = _test_database_url()
# This must happen before anything creates the database engine.
os.environ["DATABASE_URL"] = TEST_DATABASE_URL or _NOWHERE
os.environ["PUBLIC_URL"] = "http://testserver"

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.db.session import get_db, get_engine  # noqa: E402
from app.main import app  # noqa: E402

_NOT_CONFIGURED = (
    "Set TEST_DATABASE_URL in .env to a separate, empty test database. "
    "Tests never use DATABASE_URL."
)


@pytest.fixture(scope="session", autouse=True)
def migrated_test_database() -> None:
    """Bring the test database to the latest migration."""
    if not TEST_DATABASE_URL:
        return
    from alembic import command
    from alembic.config import Config

    # No ini file, so Alembic leaves pytest's logging as it is.
    config = Config()
    config.set_main_option("script_location", str(ROOT / "backend" / "alembic"))
    command.upgrade(config, "head")


@pytest.fixture(autouse=True)
def jwt_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Use a throwaway JWT secret, never the real one."""
    monkeypatch.setenv("JWT_SECRET", "test-only-secret-" + "x" * 48)
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")
    monkeypatch.setenv("JWT_EXPIRE_MINUTES", "60")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def session_factory() -> Iterator[Callable[[], Session]]:
    """Sessions inside one outer transaction that is always rolled back.

    A commit() in the app only releases a savepoint, so nothing is kept.
    """
    if not TEST_DATABASE_URL:
        pytest.fail(_NOT_CONFIGURED, pytrace=False)
    failure = None
    try:
        connection = get_engine().connect()
    except Exception as exc:
        connection, failure = None, type(exc).__name__
    if connection is None:
        pytest.fail(f"Could not connect to the database: {failure}", pytrace=False)

    transaction = connection.begin()

    def factory() -> Session:
        return Session(bind=connection, join_transaction_mode="create_savepoint")

    try:
        yield factory
    finally:
        transaction.rollback()
        connection.close()


@pytest.fixture
def client(session_factory: Callable[[], Session]) -> Iterator[TestClient]:
    def override_get_db() -> Iterator[Session]:
        with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def signup_data() -> Callable[..., dict]:
    def build(**changes: object) -> dict:
        data = {
            "email": f"test-{uuid.uuid4().hex}@example.com",
            "password": "correct-horse-battery",
            "full_name": "Test User",
            "address": "12 Test Street",
            "city": "Delhi",
            "diet": "veg",
            "allergens": ["Peanut"],
            "default_budget": 500,
        }
        data.update(changes)
        return data

    return build