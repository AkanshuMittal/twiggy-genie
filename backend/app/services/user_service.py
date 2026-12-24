import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.user import User, UserProfile
from app.schemas.user_schemas import ProfileData

PROFILE_FIELDS = set(ProfileData.model_fields)


class EmailAlreadyRegisteredError(Exception):
    pass


def normalize_email(email: str) -> str:
    return email.strip().lower()


def get_user_by_id(db: Session, user_id: uuid.UUID) -> User | None:
    return db.get(User, user_id)


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == normalize_email(email)))


def create_user(db: Session, email: str, password: str, profile: ProfileData) -> User:
    """Create a user and profile in one transaction, and commit it."""
    email = normalize_email(email)
    if get_user_by_email(db, email) is not None:
        raise EmailAlreadyRegisteredError

    user = User(
        email=email,
        password_hash=hash_password(password),
        profile=UserProfile(**profile.model_dump(mode="json", include=PROFILE_FIELDS)),
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        # Two signups can pass the check above at once. The unique index decides.
        diag = getattr(exc.orig, "diag", None)
        if getattr(diag, "constraint_name", None) == "ix_users_email":
            raise EmailAlreadyRegisteredError from None
        raise
    db.refresh(user)
    return user


def update_profile(db: Session, user: User, data: ProfileData) -> User:
    """Replace the profile of the given (authenticated) user, and commit."""
    for field, value in data.model_dump(mode="json", include=PROFILE_FIELDS).items():
        setattr(user.profile, field, value)
    db.commit()
    db.refresh(user.profile)
    return user