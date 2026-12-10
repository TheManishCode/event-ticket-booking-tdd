"""Request and response models for registration, login and token refresh."""

import uuid

from pydantic import BaseModel, EmailStr, Field

# NIST SP 800-63B-4: fifteen characters for a single-factor password, and no
# composition rules beyond that length.
MINIMUM_PASSWORD_LENGTH = 15
MAXIMUM_PASSWORD_LENGTH = 128


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=MINIMUM_PASSWORD_LENGTH, max_length=MAXIMUM_PASSWORD_LENGTH)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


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
