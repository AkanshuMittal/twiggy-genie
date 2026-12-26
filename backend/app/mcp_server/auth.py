import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import anyio
from mcp.server.auth.provider import AccessToken
from sqlalchemy.orm import Session

from app.core.security import InvalidTokenError, decode_access_token
from app.services.user_service import get_user_by_id

logger = logging.getLogger("app.mcp")


def _rejected(reason: str) -> None:
    logger.warning("mcp.auth_rejected", extra={"fields": {"reason": reason}})


# Works like the FastAPI dependency get_db: yields one session, then closes it.
SessionProvider = Callable[[], Iterator[Session]]


def open_session(provider: SessionProvider):
    return contextmanager(provider)()


class JwtTokenVerifier:
    """Returns None for any bad token, which the SDK answers with HTTP 401."""

    def __init__(self, sessions: Callable[[], SessionProvider]) -> None:
        self._sessions = sessions

    async def verify_token(self, token: str) -> AccessToken | None:
        # The database call is blocking, so it runs on a worker thread.
        return await anyio.to_thread.run_sync(self._verify, token)

    def _verify(self, token: str) -> AccessToken | None:
        try:
            user_id = decode_access_token(token)
        except InvalidTokenError:
            _rejected("invalid_or_expired_token")
            return None
        with open_session(self._sessions()) as db:
            user = get_user_by_id(db, user_id)
            if user is None or not user.is_active:
                _rejected("unknown_or_inactive_user")
                return None
        return AccessToken(
            token=token, client_id=str(user_id), scopes=[], subject=str(user_id)
        )