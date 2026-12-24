from sqlalchemy.orm import Session

from app.core.security import dummy_password_hash, verify_password
from app.models.user import User
from app.services.user_service import get_user_by_email


class InvalidCredentialsError(Exception):
    pass


def authenticate_user(db: Session, email: str, password: str) -> User:
    user = get_user_by_email(db, email)
    password_hash = user.password_hash if user else dummy_password_hash()
    password_matches = verify_password(password, password_hash)

    if user is None or not password_matches or not user.is_active:
        raise InvalidCredentialsError
    return user