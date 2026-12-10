"""Authentication endpoints."""

import logging
import time

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_session
from app.core.errors import AppError
from app.core.rate_limit import (
    account_backoff,
    address_failures,
    caller_address,
    login_limiter,
)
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
    """The calling address as the app sees it, through a trusted proxy if there is one."""
    return caller_address(request)


def _token_response(user: User) -> TokenResponse:
    return TokenResponse(
        access_token=create_access_token(user),
        refresh_token=create_refresh_token(user),
        expires_in=get_settings().access_token_minutes * 60,
        user=UserResponse.model_validate(user),
    )


def _pause(seconds: float) -> None:
    """Make a guessing caller wait. Tests replace this with a recorder."""
    time.sleep(seconds)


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
def login(payload: LoginRequest, request: Request, session: Session = Depends(get_session)) -> TokenResponse:
    """Sign in, with a cost for guessing and no lock on the account.

    A wrong password for a real account and a wrong password for an unknown one
    cost the same and answer the same, so the response says nothing about which
    addresses exist. Repeated failures against one account slow that account
    down; a correct password still gets in, because a stranger must not be able
    to take the owner's sign-in away. Repeated failures from one address earn a
    429 once the address is clearly guessing, and that budget is generous enough
    for a shared office or campus network.
    """
    address = _client_ip(request)
    address_key = f"login:ip:{address}"
    account_key = f"login:email:{payload.email.lower()}"
    try:
        user = auth_service.authenticate(session, email=payload.email, password=payload.password)
    except AppError:
        delay = account_backoff.record_failure(account_key)
        address_failures.record_failure(address_key)
        wait = address_failures.retry_after(address_key)
        if wait:
            logging.getLogger("app.auth").info("login_throttled reason=address_budget wait_seconds=%s", wait)
            raise AppError(*_THROTTLED, 429, headers={"Retry-After": str(wait)}) from None
        if delay:
            _pause(delay)
        raise
    account_backoff.clear(account_key)
    address_failures.clear(address_key)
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
