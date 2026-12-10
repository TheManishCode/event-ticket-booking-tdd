"""Request and response models for registration, login and token refresh."""

import uuid

from pydantic import BaseModel, EmailStr, Field, field_validator

# NIST SP 800-63B-4: fifteen characters for a single-factor password, and no
# composition rules beyond that length.
MINIMUM_PASSWORD_LENGTH = 15
MAXIMUM_PASSWORD_LENGTH = 128


def _trimmed_email(value: object) -> object:
    """An email pasted with a space around it is the same email."""
    return value.strip() if isinstance(value, str) else value


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=MINIMUM_PASSWORD_LENGTH, max_length=MAXIMUM_PASSWORD_LENGTH)

    _email_is_trimmed = field_validator("email", mode="before")(_trimmed_email)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)

    _email_is_trimmed = field_validator("email", mode="before")(_trimmed_email)


class PasswordResetRequest(BaseModel):
    email: EmailStr

    _email_is_trimmed = field_validator("email", mode="before")(_trimmed_email)


class PasswordResetConfirm(BaseModel):
    token: str = Field(min_length=1, max_length=512)
    password: str = Field(min_length=MINIMUM_PASSWORD_LENGTH, max_length=MAXIMUM_PASSWORD_LENGTH)


class RefreshRequest(BaseModel):
    """The refresh token normally arrives in the HttpOnly cookie.

    A body field is still accepted for a client that has no cookie jar, but the
    browser path never uses it: putting the token where a script can read it is
    what the cookie exists to avoid.
    """

    refresh_token: str | None = Field(default=None, min_length=1, max_length=4096)


class UserResponse(BaseModel):
    id: uuid.UUID
    email: EmailStr
    role: str

    model_config = {"from_attributes": True}


class TokenResponse(BaseModel):
    """The access token and who it belongs to.

    The refresh token is deliberately absent: it is set as an HttpOnly cookie, so
    no script on the page, and nothing reading this JSON, ever holds it.
    """

    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserResponse


class LogoutRequest(BaseModel):
    """The refresh token, so a session can be ended after its access token expired."""

    refresh_token: str | None = None
