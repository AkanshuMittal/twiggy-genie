import uuid
from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import get_db, get_engine
from app.main import app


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

    A commit() in the app only releases a savepoint, so nothing stays in Neon.
    """
    failure = None
    try:
        connection = get_engine().connect()
    except Exception as exc:
        failure = type(exc).__name__
    if failure:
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