"""Authentication endpoints."""

import logging
import time
import uuid

from fastapi import APIRouter, Depends, Request, Response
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
    TOKEN_TYPE_ACCESS,
    TOKEN_TYPE_REFRESH,
    create_access_token,
    create_refresh_token,
    decode_token,
    get_current_user,
)
from app.models.user import User
from app.schemas.auth import (
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from app.services import auth_service, session_service

router = APIRouter(prefix="/api/auth", tags=["auth"])

_THROTTLED = ("TOO_MANY_ATTEMPTS", "Too many attempts. Please wait a moment and try again.")


def _client_ip(request: Request) -> str:
    """The calling address as the app sees it, through a trusted proxy if there is one."""
    return caller_address(request)


def _token_response(session: Session, user: User, session_id: uuid.UUID) -> TokenResponse:
    """Mint the pair for an existing session. The refresh token it returns is the
    one the session is keyed on, so the caller stores the hash of what it sends."""
    refresh_token = create_refresh_token(user, session_id)
    session_service.store_refresh(session, session_id, refresh_token)
    return TokenResponse(
        access_token=create_access_token(user, session_id),
        refresh_token=refresh_token,
        expires_in=get_settings().access_token_minutes * 60,
        user=UserResponse.model_validate(user),
    )


def _new_session_response(session: Session, user: User) -> TokenResponse:
    """Open a session on sign-in and return tokens bound to it."""
    record = session_service.start(session, user_id=user.id)
    return _token_response(session, user, record.id)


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
    return _new_session_response(session, user)


@router.post("/refresh", response_model=TokenResponse)
def refresh(
    payload: RefreshRequest, request: Request, session: Session = Depends(get_session)
) -> TokenResponse:
    """Trade a refresh token for a new pair, rotating the one presented.

    Rotation is what makes a copied refresh token useful only until the real
    device next refreshes; after that the copy is a replay, and a replay ends the
    session rather than handing the thief a fresh pair.
    """
    keys = [f"refresh:ip:{_client_ip(request)}"]
    _guard(keys)
    login_limiter.record_failure(keys[0])
    claims = decode_token(payload.refresh_token, expected_type=TOKEN_TYPE_REFRESH)
    user = session.get(User, _user_id(claims))
    if user is None:
        raise AppError("INVALID_TOKEN", "That token is not valid.", 401)
    record = session_service.rotate(
        session,
        refresh_token=payload.refresh_token,
        new_refresh_token=create_refresh_token(user, _as_session_id(claims)),
    )
    return _token_response(session, user, record.id)


@router.post("/logout", status_code=204)
def logout(
    request: Request,
    payload: LogoutRequest | None = None,
    session: Session = Depends(get_session),
) -> Response:
    """End the session behind this token, so signing out means something.

    A caller whose access token has already expired can still present the refresh
    token, because otherwise the browser's copy would stay live for its full life.
    """
    credentials = request.headers.get("authorization", "")
    if credentials.lower().startswith("bearer "):
        try:
            claims = decode_token(credentials[7:], expected_type=TOKEN_TYPE_ACCESS)
        except AppError:
            claims = None
        if claims and claims.get("sid"):
            session_service.revoke(session, _as_session_id(claims))
    if payload is not None and payload.refresh_token:
        session_service.revoke_by_refresh_token(session, payload.refresh_token)
    return Response(status_code=204)


def _as_session_id(claims: dict) -> uuid.UUID | None:
    value = claims.get("sid")
    if not value:
        return None
    try:
        return uuid.UUID(value)
    except (TypeError, ValueError):
        return None


def _user_id(claims: dict):
    try:
        return uuid.UUID(claims["sub"])
    except (KeyError, ValueError) as exc:
        raise AppError("INVALID_TOKEN", "That token is not valid.", 401) from exc


@router.get("/me", response_model=UserResponse)
def me(user: User = Depends(get_current_user)) -> UserResponse:
    """Return the signed-in user, which also proves the token works."""
    return UserResponse.model_validate(user)
