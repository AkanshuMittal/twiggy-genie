from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    """Create one shared engine, on first use."""
    url = get_settings().sqlalchemy_url()
    try:
        return create_engine(
            url,
            pool_pre_ping=True,  # replace connections that Neon has closed
            pool_recycle=300,
            pool_size=5,
            max_overflow=5,
            hide_parameters=True,  # keep query values out of errors and logs
            connect_args={
                "connect_timeout": 10,
                # Server-side prepared statements can fail behind a connection pooler.
                "prepare_threshold": None,
            },
        )
    except (ArgumentError, ValueError):
        # "from None" drops the original error, which may quote the URL.
        raise RuntimeError("DATABASE_URL is not a valid database URL") from None


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, always closed.

    Code that writes data must call commit(). Uncommitted work is rolled back.
    """
    with get_session_factory()() as session:
        yield session