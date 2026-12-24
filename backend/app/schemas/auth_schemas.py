from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr

from app.schemas.user_schemas import ProfileData


class SignupRequest(ProfileData):
    email: EmailStr
    password: SecretStr = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: SecretStr = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"