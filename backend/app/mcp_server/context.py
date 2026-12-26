## The authenticated user and a database session for one tool call

import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.mcpserver.exceptions import ToolError
from sqlalchemy.orm import Session

from app.mcp_server.auth import SessionProvider, open_session
from app.models.user import User
from app.services.user_service import get_user_by_id


@contextmanager
def user_context(
    sessions: Callable[[], SessionProvider],
) -> Iterator[tuple[Session, User]]:
    """The user comes only from the verified token, never from a tool argument."""
    token = get_access_token()
    if token is None or token.subject is None:
        raise ToolError("Not authenticated")
    with open_session(sessions()) as db:
        user = get_user_by_id(db, uuid.UUID(token.subject))
        if user is None or not user.is_active:
            raise ToolError("Not authenticated")
        yield db, user