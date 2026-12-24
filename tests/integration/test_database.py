import pytest
from sqlalchemy import text

from app.db.session import get_db, get_engine


def test_database_connection() -> None:
    failure = None
    result = None
    try:
        with get_engine().connect() as connection:
            result = connection.execute(text("SELECT 1")).scalar_one()
    except RuntimeError as exc:
        failure = str(exc)  # our own configuration messages, safe to show
    except Exception as exc:
        failure = type(exc).__name__  # the full error could reveal connection details

    if failure:
        # pytrace=False stops pytest printing function arguments, such as the password.
        pytest.fail(f"Could not connect to the database: {failure}", pytrace=False)

    assert result == 1


def test_get_db_provides_working_session() -> None:
    failure = None
    result = None
    dependency = get_db()
    try:
        session = next(dependency)
        result = session.execute(text("SELECT 1")).scalar_one()
    except Exception as exc:
        failure = type(exc).__name__
    finally:
        dependency.close()

    if failure:
        pytest.fail(f"Database session failed: {failure}", pytrace=False)

    assert result == 1