"""Authentication endpoints."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_session
from app.core.errors import AppError
from app.core.rate_limit import login_limiter
from app.core.security import (
    TOKEN_TYPE_REFRESH,
    create_access_token,
    create_refresh_token,
    decode_token,
    get_current_user,
)
from app.models.user import User
from app.schemas.auth import (
    LoginRequest,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from app.services import auth_service

router = APIRouter(prefix="/api/auth", tags=["auth"])

_THROTTLED = ("TOO_MANY_ATTEMPTS", "Too many attempts. Please wait a moment and try again.")


def _client_ip(request: Request) -> str:
    """The calling address as the app sees it.

    Forwarded headers are only trusted when a proxy is explicitly in front, so
    this uses the socket peer and documents the choice in docs/improvements.md.
    """
    return request.client.host if request.client else "unknown"


def _token_response(user: User) -> TokenResponse:
    return TokenResponse(
        access_token=create_access_token(user),
        refresh_token=create_refresh_token(user),
        expires_in=get_settings().access_token_minutes * 60,
        user=UserResponse.model_validate(user),
    )


def _guard(keys: list[str]) -> None:
    retry_after = max(login_limiter.retry_after(key) for key in keys)
    if retry_after:
        raise AppError(*_THROTTLED, 429, headers={"Retry-After": str(retry_after)})


@router.post("/register", response_model=UserResponse, status_code=201)
def register(
    payload: RegisterRequest, request: Request, session: Session = Depends(get_session)
) -> UserResponse:
    keys = [f"register:ip:{_client_ip(request)}"]
    _guard(keys)
    login_limiter.record_failure(keys[0])
    user = auth_service.register(session, email=payload.email, password=payload.password)
    return UserResponse.model_validate(user)


@router.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest, request: Request, session: Session = Depends(get_session)
) -> TokenResponse:
    keys = [
        f"login:ip:{_client_ip(request)}",
        f"login:email:{payload.email.lower()}",
    ]
    _guard(keys)
    try:
        user = auth_service.authenticate(session, email=payload.email, password=payload.password)
    except AppError:
        for key in keys:
            login_limiter.record_failure(key)
        raise
    for key in keys:
        login_limiter.clear(key)
    return _token_response(user)


@router.post("/refresh", response_model=TokenResponse)
def refresh(
    payload: RefreshRequest, request: Request, session: Session = Depends(get_session)
) -> TokenResponse:
    """Trade a refresh token for a fresh short-lived access token."""
    keys = [f"refresh:ip:{_client_ip(request)}"]
    _guard(keys)
    login_limiter.record_failure(keys[0])
    claims = decode_token(payload.refresh_token, expected_type=TOKEN_TYPE_REFRESH)
    user = session.get(User, _user_id(claims))
    if user is None:
        raise AppError("INVALID_TOKEN", "That token is not valid.", 401)
    return _token_response(user)


def _user_id(claims: dict):
    import uuid

    try:
        return uuid.UUID(claims["sub"])
    except (KeyError, ValueError) as exc:
        raise AppError("INVALID_TOKEN", "That token is not valid.", 401) from exc


@router.get("/me", response_model=UserResponse)
def me(user: User = Depends(get_current_user)) -> UserResponse:
    """Return the signed-in user, which also proves the token works."""
    return UserResponse.model_validate(user)
