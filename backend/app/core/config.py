from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, PositiveFloat, PositiveInt, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8-sig",  # tolerates the BOM some Windows editors add
        env_ignore_empty=True,
        extra="ignore",
        hide_input_in_errors=True,
    )

    database_url: SecretStr = SecretStr("")
    jwt_secret: SecretStr = SecretStr("")
    jwt_algorithm: Literal["HS256", "HS384", "HS512"] = "HS256"
    jwt_expire_minutes: int = Field(default=60, gt=0, le=60 * 24 * 30)
    
    # Where clients reach this server, e.g. https://your-app.run.app
    public_url: str = "http://127.0.0.1:8000"
    # A separate database for automated tests. Read only by tests/conftest.py.
    test_database_url: SecretStr = SecretStr("")

    # Seconds spent in PLACED, ACCEPTED, PREPARING and OUT_FOR_DELIVERY (proposed).
    order_step_seconds: tuple[PositiveInt, PositiveInt, PositiveInt, PositiveInt] = (
        60,
        60,
        300,
        600,
    )
    
    travel_speed_kmph: float = Field(default=20, gt=0, le=200)

    # (up to this many km, fee in rupees). Beyond the last entry: no delivery.
    delivery_fee_bands: tuple[tuple[PositiveFloat, PositiveInt], ...] = (
        (2, 20),
        (5, 30),
        (8, 40),
        (12, 50),
    )

    @field_validator("delivery_fee_bands")
    @classmethod
    def bands_must_ascend(cls, bands):
        limits = [limit for limit, _ in bands]
        if not limits or limits != sorted(set(limits)):
            raise ValueError("Delivery fee bands need ascending, unique distances")
        return bands

    def jwt_key(self) -> str:
        """Return the JWT signing secret, refusing a missing or short one."""
        key = self.jwt_secret.get_secret_value()
        if len(key.encode()) < 32:
            raise RuntimeError("JWT_SECRET must be set and at least 32 characters long")
        return key

    def sqlalchemy_url(self) -> str:
        """Return DATABASE_URL with the psycopg (version 3) driver selected."""
        url = self.database_url.get_secret_value().strip()
        if not url:
            raise RuntimeError(
                "DATABASE_URL is not set. Add it to the .env file in the project root."
            )

        for prefix in ("postgresql+psycopg://", "postgresql://", "postgres://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url.removeprefix(prefix)

        # Never include the value in this message: it may contain the password.
        raise RuntimeError("DATABASE_URL must start with postgresql://")


@lru_cache
def get_settings() -> Settings:
    return Settings()