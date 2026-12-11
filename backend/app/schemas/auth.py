"""Request and response models for registration, login and token refresh."""

import uuid

from pydantic import BaseModel, EmailStr, Field, ValidationInfo, field_validator

from app.core.passwords import (
    refuse_if_breached,
    refuse_if_common,
    refuse_if_predictable,
)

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

    @field_validator("password")
    @classmethod
    def _password_is_acceptable(cls, value: str, info: ValidationInfo) -> str:
        """All three checks on the field, so the refusal lands on the field.

        A model-level validator raises an error with no field attached, and the API
        answers "check the highlighted fields" with nothing highlighted: the person
        typing gets no reason. Keeping it on the password field means the message
        reaches the form.
        """
        refuse_if_common(value)
        email = info.data.get("email")
        refuse_if_predictable(value, email=str(email) if email else None)
        refuse_if_breached(value)
        return value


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

    @field_validator("password")
    @classmethod
    def _password_is_acceptable(cls, value: str) -> str:
        refuse_if_common(value)
        refuse_if_predictable(value)
        refuse_if_breached(value)
        return value


class ChangePasswordRequest(BaseModel):
    """The old password, the new one, and a code when the account has a factor."""

    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(
        min_length=MINIMUM_PASSWORD_LENGTH, max_length=MAXIMUM_PASSWORD_LENGTH
    )
    code: str | None = Field(default=None, max_length=64)

    @field_validator("new_password")
    @classmethod
    def _new_password_is_acceptable(cls, value: str) -> str:
        refuse_if_common(value)
        refuse_if_predictable(value)
        refuse_if_breached(value)
        return value


class MfaSetupResponse(BaseModel):
    """The secret, and the same secret as a link an authenticator app can read."""

    secret: str
    otpauth_uri: str


class MfaConfirmRequest(BaseModel):
    """The six digits from the authenticator app."""

    code: str = Field(min_length=6, max_length=6)


class MfaRecoveryCodesResponse(BaseModel):
    """Shown once, at enrolment or when the set is replaced. Never again."""

    recovery_codes: list[str]


class MfaDisableRequest(BaseModel):
    password: str = Field(min_length=1, max_length=128)


class MfaRemainingResponse(BaseModel):
    remaining: int


class MfaChallengeRequest(BaseModel):
    """A code from the app, or one of the recovery codes, spent against a receipt."""

    challenge_token: str = Field(min_length=1, max_length=4096)
    code: str = Field(min_length=1, max_length=32)


class MfaChallengeResponse(BaseModel):
    """The password was right and a second factor is still owed.

    No access token here: this is a receipt, not a session. It is deliberately
    shaped like a refusal to a caller that does not go on to finish the sign-in.
    """

    mfa_required: bool = True
    challenge_token: str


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
    mfa_enabled: bool = False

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
