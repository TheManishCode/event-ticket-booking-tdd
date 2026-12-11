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
    caller_address,
)
from app.core.security import (
    TOKEN_TYPE_ACCESS,
    TOKEN_TYPE_REFRESH,
    create_access_token,
    create_mfa_challenge_token,
    create_refresh_token,
    decode_token,
    get_current_session_id,
    get_current_user,
)
from app.core.shared_limits import (
    auth_caller_window,
    login_account_failures,
    login_address_failures,
    refresh_caller_window,
    reset_caller_window,
    reset_email_window,
    reset_unattributed_window,
)
from app.models.user import User
from app.repositories import user_repository
from app.schemas.auth import (
    ChangePasswordRequest,
    LoginRequest,
    LogoutRequest,
    MfaChallengeRequest,
    MfaChallengeResponse,
    MfaConfirmRequest,
    MfaDisableRequest,
    MfaRecoveryCodesResponse,
    MfaRemainingResponse,
    MfaSetupResponse,
    PasswordResetConfirm,
    PasswordResetRequest,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from app.services import (
    account_guard,
    auth_service,
    mfa_service,
    password_reset_service,
    session_service,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _throttled(wait_seconds: int) -> tuple[str, str]:
    """A refusal that says why and for how long.

    "Please wait a moment" leaves an honest person with a correct password
    wondering whether the password is wrong. Naming the wait costs an attacker
    nothing they cannot see from their own attempts, and it stops someone from
    resetting a password that was right all along.
    """
    unit = "second" if wait_seconds == 1 else "seconds"
    return ("TOO_MANY_ATTEMPTS", f"Too many attempts. Try again in {wait_seconds} {unit}.")


def _client_ip(request: Request) -> str | None:
    """The calling address as the app sees it, through a trusted proxy if there is one.

    None when it genuinely cannot be known. Callers must treat that as "do not
    meter this by network" rather than as a value: a placeholder would be one
    bucket shared by every caller, which is a denial of service waiting to happen.
    """
    return caller_address(request)


def _set_refresh_cookie(response: Response, refresh_token: str) -> None:
    """Put the refresh token where a reload can find it and page script cannot.

    Scoped to the auth paths so it is not attached to ordinary API calls, and
    HttpOnly so no script on the page can read it. Secure and SameSite come from
    settings, because a split origin needs different values than a single one.
    """
    settings = get_settings()
    response.set_cookie(
        key=settings.refresh_cookie_name_effective,
        value=refresh_token,
        max_age=settings.refresh_token_minutes * 60,
        path="/api/auth",
        domain=settings.refresh_cookie_domain or None,
        secure=settings.refresh_cookie_secure_effective,
        httponly=True,
        samesite=settings.refresh_cookie_samesite,
    )


def _clear_refresh_cookie(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        key=settings.refresh_cookie_name_effective,
        path="/api/auth",
        domain=settings.refresh_cookie_domain or None,
        secure=settings.refresh_cookie_secure_effective,
        httponly=True,
        samesite=settings.refresh_cookie_samesite,
    )


def _token_response(session: Session, user: User, session_id: uuid.UUID, response: Response) -> TokenResponse:
    """Mint the pair for an existing session.

    The access token goes in the body and the refresh token goes in the cookie,
    keyed by the hash the session stores. The body never carries the refresh
    token: a value in JSON is a value a script can read.
    """
    refresh_token = create_refresh_token(user, session_id)
    session_service.store_refresh(session, session_id, refresh_token)
    _set_refresh_cookie(response, refresh_token)
    return TokenResponse(
        access_token=create_access_token(user, session_id),
        expires_in=get_settings().access_token_minutes * 60,
        user=UserResponse.model_validate(user),
    )


def _new_session_response(
    session: Session, user: User, response: Response, *, second_factor_proved: bool = False
) -> TokenResponse:
    """Open a session on sign-in and return tokens bound to it."""
    record = session_service.start(
        session, user_id=user.id, second_factor_proved=second_factor_proved
    )
    return _token_response(session, user, record.id, response)


def _pause(seconds: float) -> None:
    """Make a guessing caller wait. Tests replace this with a recorder."""
    time.sleep(seconds)


def _sleep(seconds: float) -> None:
    """The padding sleep. Separate from _pause so tests can tell them apart."""
    time.sleep(seconds)


def _clock() -> float:
    """Monotonic time, behind a name a test can replace."""
    return time.monotonic()


def _guard(limiter, keys: list[str]) -> None:
    """Refuse when one of these keys has spent its budget. No keys, no refusal."""
    if not keys:
        return
    retry_after = max(limiter.retry_after(key) for key in keys)
    if retry_after:
        raise AppError(*_throttled(retry_after), 429, headers={"Retry-After": str(retry_after)})


def _spend(window, session: Session, keys: list[str]) -> int:
    """Spend one request against each key, refusing when one is out of budget.

    Returns how many requests the key had already spent, so the log line can say
    which budget a refusal came from. The refusal is decided on the request
    alone: the address it names, the caller it came from. Whether that address
    has an account is never consulted, so the same caller gets the same refusal
    for either.
    """
    spent = 0
    for key in keys:
        try:
            retry_after = window.hit(session, key)
        except Exception:
            # A budget that cannot be counted is a budget that is not there, and
            # the moment the store is unavailable is the moment the guard is
            # worth most. Answering "allowed" here would make the limiter fail
            # open exactly under the load it exists for, so the request is
            # refused instead: a caller loses one retry, the address keeps its
            # three messages.
            logging.getLogger("app.auth").exception("rate_limit_store_failed key=%s", key)
            raise AppError(
                "rate_limit_unavailable",
                "This is not available right now. Try again shortly.",
                503,
            ) from None
        spent = window.spent(session, key)
        if retry_after:
            raise AppError(*_throttled(retry_after), 429, headers={"Retry-After": str(retry_after)})
    return spent


def _backoff_delay(failures: int) -> float:
    """How long a caller waits after this many failures against one address typed.

    Doubling from the first failure past the threshold and capped, exactly as the
    in-process schedule decided it: the count is shared now, the shape is not.
    """
    settings = get_settings()
    over = failures - settings.login_backoff_after
    if over <= 0:
        return 0.0
    return min(settings.login_backoff_step_seconds * (2 ** (over - 1)), settings.login_backoff_max_seconds)


def _count(limiter, keys: list[str]) -> None:
    """Spend one attempt against each key."""
    for key in keys:
        limiter.record_failure(key)


UNATTRIBUTED = "unattributed"


def _peer(request: Request) -> str:
    """The socket peer, as raw as the app saw it."""
    return request.client.host if request.client else ""


def _forwarded(request: Request) -> str:
    """The forwarded header, verbatim, so the log shows what the key was made from."""
    return request.headers.get("x-forwarded-for", "")


def _address_keys(request: Request) -> list[str]:
    """Meter keys for this caller's network, or none when the network is unknowable.

    The value is the bare address: the window's own name is the prefix, and
    prefixing here as well stored `reset:ip:reset:ip:...`, which counts correctly
    and reads like a bug.
    """
    address = _client_ip(request)
    return [address] if address else []


def _pad_response(started: float) -> None:
    """Hold an answer until a fixed floor has passed.

    Two paths that do different work take different times, and a stopwatch is a
    cheap way to learn which one ran. The floor is well above either path's real
    cost, so both answers leave at the same moment and the difference stops
    being readable.
    """
    floor = get_settings().auth_response_floor_ms / 1000
    remaining = floor - (_clock() - started)
    if remaining > 0:
        _sleep(remaining)


@router.post("/register", status_code=201)
def register(
    payload: RegisterRequest, request: Request, session: Session = Depends(get_session)
) -> dict:
    """Sign up. The answer is the same constant whether or not the address is known.

    It used to return the account record, which handed an unauthenticated stranger
    the id, the email, the role and whether a second factor was on for any address
    that already had an account. The admin address is in the public README, so that
    was a free description of the account worth attacking. The response now carries
    nothing about any account: a new address and an existing one get these same two
    fields, and the owner of an existing one is told by mail instead.
    """
    address_keys = _address_keys(request)
    # Only the caller is metered here. A per-address budget would answer 429 for
    # one address and 201 for another, which is the same oracle as the response
    # body was: the caller learns whether the address has an account without
    # ever reading a field. The address still gets a notice budget inside the
    # service, but that budget only decides whether to send mail; it never
    # changes the answer.
    _spend(auth_caller_window, session, address_keys)
    auth_service.register(session, email=payload.email, password=payload.password)
    return {"status": "accepted"}


@router.post("/login", response_model=TokenResponse | MfaChallengeResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
) -> TokenResponse | MfaChallengeResponse:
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
    # A request with no derivable address is metered against one shared budget,
    # not let through: it is still a request, and a free pass for whoever cannot
    # be attributed is the hole this closes.
    address_key = address or UNATTRIBUTED
    logging.getLogger("app.auth").info(
        "login_metered caller=%s peer=%s header=%s",
        f"{login_address_failures.name}:{address_key}",
        _peer(request),
        _forwarded(request),
    )
    account_key = payload.email.lower()
    try:
        user = auth_service.authenticate(session, email=payload.email, password=payload.password)
    except AppError:
        # The caller's budget is read before the failure is counted, so the number
        # in the setting is the number of failures a caller gets: fifty of them
        # answer 401, and the fifty-first is refused without being counted. The
        # other order answers the fiftieth with a 429, which is one guess fewer
        # than the setting says.
        wait = login_address_failures.retry_after(session, address_key)
        if wait:
            logging.getLogger("app.auth").info("login_throttled reason=address_budget wait_seconds=%s", wait)
            raise AppError(*_throttled(wait), 429, headers={"Retry-After": str(wait)}) from None
        # Both counts live in the database: a count kept in one process is half a
        # count on a host with two, which is half a delay and half a budget.
        delay = _backoff_delay(login_account_failures.record(session, account_key))
        login_address_failures.record(session, address_key)
        # The ceiling is per account, so it needs the account: a wrong password for
        # an address that has no account counts toward nothing, which is also why
        # it cannot be used to lock somebody else's.
        known = user_repository.get_by_email(session, payload.email)
        account_guard.note_failure(session, user_id=known.id if known is not None else None)
        if delay:
            _pause(delay)
        raise
    login_account_failures.clear(session, account_key)
    account_guard.note_success(session, user_id=user.id)
    if account_guard.locked(user):
        # Only reachable with the right password, so this tells the owner what
        # happened without telling a stranger the address exists.
        logging.getLogger("app.auth").info("login_account_locked user_id=%s", user.id)
        raise AppError(
            "MFA_LOCKED",
            "Too many failed sign-ins locked this account's second factor. We have "
            "emailed the address a way back: reset the password, then set the "
            "authenticator up again.",
            403,
        )
    # The caller's budget is deliberately not cleared. Clearing the address typed
    # is right, so one person's typos do not follow them around; clearing the
    # caller would let anyone holding one working account sign in, wipe their own
    # budget, and then guess other accounts at fifty per ten minutes for ever.
    if user.mfa_enabled_at is not None:
        # The password was right, so there is nothing left to hide: the account
        # has a second factor, and this receipt can only be spent at the
        # challenge endpoint, for five minutes, with a code.
        logging.getLogger("app.auth").info("login_mfa_required user_id=%s", user.id)
        return MfaChallengeResponse(challenge_token=create_mfa_challenge_token(user))
    return _new_session_response(session, user, response)


@router.post("/refresh", response_model=TokenResponse)
def refresh(
    request: Request,
    response: Response,
    payload: RefreshRequest | None = None,
    session: Session = Depends(get_session),
) -> TokenResponse:
    """Trade a refresh token for a new pair, rotating the one presented.

    Rotation is what makes a copied refresh token useful only until the real
    device next refreshes; after that the copy is a replay, and a replay ends the
    session rather than handing the thief a fresh pair.
    """
    address_keys = _address_keys(request)
    _spend(refresh_caller_window, session, address_keys)
    presented = _refresh_token_from(request, payload)
    if not presented:
        raise AppError("INVALID_TOKEN", "That token is not valid.", 401)
    claims = decode_token(presented, expected_type=TOKEN_TYPE_REFRESH)
    user = session.get(User, _user_id(claims))
    if user is None:
        raise AppError("INVALID_TOKEN", "That token is not valid.", 401)
    record = session_service.rotate(
        session,
        refresh_token=presented,
        new_refresh_token=create_refresh_token(user, _as_session_id(claims)),
    )
    return _token_response(session, user, record.id, response)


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
    presented = _refresh_token_from(request, payload)
    if presented:
        session_service.revoke_by_refresh_token(session, presented)
    response = Response(status_code=204)
    _clear_refresh_cookie(response)
    return response


def _refresh_token_from(request: Request, payload: object | None) -> str | None:
    """What the caller presented: a body token if it named one, else the cookie.

    A browser sends only the cookie; a client with no cookie jar sends the body.
    The body wins when both are present, so the token a caller names is the token
    that is judged, rather than a fresh cookie quietly standing in for a stale one.
    """
    from_body = getattr(payload, "refresh_token", None)
    if from_body:
        return from_body
    return request.cookies.get(get_settings().refresh_cookie_name_effective)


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


@router.post("/password-reset/request", status_code=202)
def request_password_reset(
    payload: PasswordResetRequest, request: Request, session: Session = Depends(get_session)
) -> dict:
    """Ask for a reset link.

    Answers the same whether or not the address has an account, so this cannot be
    used to find out who does, and the owner is the only one told.
    """
    started = _clock()
    address_keys = _address_keys(request)
    # The budget that protects the person is the one keyed on the address being
    # written to: three messages in fifteen minutes, whether they come from one
    # network or twenty. What it really bounds is how many live links exist for
    # one person at a time, which is why it stays even when mail is wired up.
    email_keys = [payload.email.strip().lower()]
    # Both budgets are counted in the database, not in this process: a host that
    # runs two processes must not hand out two budgets, and a dictionary does.
    if address_keys:
        caller_spent = _spend(reset_caller_window, session, address_keys)
    else:
        # No caller address to meter: one shared budget with a much larger limit,
        # rather than no budget at all. A request nobody can attribute is still a
        # request, and a free pass for it is the hole this closes.
        address_keys = [UNATTRIBUTED]
        caller_spent = _spend(reset_unattributed_window, session, address_keys)
    address_spent = _spend(reset_email_window, session, email_keys)
    # The raw peer, the raw header and the key settled on, all three: without the
    # inputs, a refusal cannot be told from a different bucket, and a caller whose
    # key changes between requests looks like a working limit.
    logging.getLogger("app.auth").info(
        "reset_metered caller=%s peer=%s header=%s caller_spent=%s address_spent=%s",
        f"reset:ip:{address_keys[0]}",
        _peer(request),
        _forwarded(request),
        caller_spent,
        address_spent,
    )
    password_reset_service.request(session, email=payload.email)
    _pad_response(started)
    return {"status": "accepted"}


@router.post("/password-reset/confirm", status_code=204)
def confirm_password_reset(
    payload: PasswordResetConfirm, session: Session = Depends(get_session)
) -> Response:
    """Spend the link: the new password applies, and every session it opened ends.

    Deliberately absent: anything that clears the second factor. Enrolment tells
    a person that losing their phone and their recovery codes means no way back
    into the account, and that sentence is only true while a password reset
    cannot take the second factor off. A reset is reachable with the mailbox
    alone, so clearing it here would make the mailbox a way around two-step
    sign-in. Someone who has lost both needs an administrator, which is exactly
    what the enrolment page promises.
    """
    password_reset_service.confirm(session, token=payload.token, password=payload.password)
    return Response(status_code=204)


@router.post("/mfa/setup", response_model=MfaSetupResponse)
def mfa_setup(
    user: User = Depends(get_current_user), session: Session = Depends(get_session)
) -> MfaSetupResponse:
    """Start enrolling an authenticator app for the signed-in account."""
    secret, uri = mfa_service.begin_setup(session, user=user)
    return MfaSetupResponse(secret=secret, otpauth_uri=uri)


@router.post("/mfa/enable", response_model=MfaRecoveryCodesResponse)
def mfa_enable(
    payload: MfaConfirmRequest,
    user: User = Depends(get_current_user),
    session_id: uuid.UUID = Depends(get_current_session_id),
    session: Session = Depends(get_session),
) -> MfaRecoveryCodesResponse:
    """Turn it on, once a code proves the app holds the secret, and hand over the codes.

    The session that enrolled has just proved the factor, so it is marked verified
    here. Without that, an administrator who sets up their authenticator would
    still be refused by the admin routes until they signed in again, and the way
    back from the new rule would look like a lockout.
    """
    codes = mfa_service.confirm_setup(session, user=user, code=payload.code)
    session_service.mark_verified(session, session_id)
    return MfaRecoveryCodesResponse(recovery_codes=codes)


@router.post("/mfa/disable", status_code=204)
def mfa_disable(
    payload: MfaDisableRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    """Turn it off. The password is required: a borrowed session must not be enough."""
    mfa_service.disable(session, user=user, password=payload.password)
    return Response(status_code=204)


@router.post("/mfa/recovery-codes", response_model=MfaRecoveryCodesResponse)
def mfa_new_recovery_codes(
    payload: MfaConfirmRequest,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> MfaRecoveryCodesResponse:
    """Replace the recovery codes. Spending a current code is the price of a new set."""
    codes = mfa_service.regenerate_recovery_codes(session, user=user, code=payload.code)
    return MfaRecoveryCodesResponse(recovery_codes=codes)


@router.get("/mfa/recovery-codes", response_model=MfaRemainingResponse)
def mfa_remaining_recovery_codes(
    user: User = Depends(get_current_user), session: Session = Depends(get_session)
) -> MfaRemainingResponse:
    """How many recovery codes are left. The codes themselves are never readable."""
    return MfaRemainingResponse(
        remaining=mfa_service.remaining_recovery_codes(session, user=user)
    )


@router.post("/mfa/challenge", response_model=TokenResponse)
def mfa_challenge(
    payload: MfaChallengeRequest,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
) -> TokenResponse:
    """Finish a sign-in that owed a second factor: app code or recovery code."""
    try:
        user = mfa_service.verify_challenge(
            session, token=payload.challenge_token, code=payload.code
        )
    except AppError:
        account_guard.note_failure(session, user_id=mfa_service.subject_of(payload.challenge_token))
        raise
    account_guard.note_success(session, user_id=user.id)
    # The code just proved the factor, so this session carries that fact and the
    # admin routes can read it.
    return _new_session_response(session, user, response, second_factor_proved=True)


@router.post("/change-password", status_code=204)
def change_password(
    payload: ChangePasswordRequest,
    user: User = Depends(get_current_user),
    session_id: uuid.UUID = Depends(get_current_session_id),
    session: Session = Depends(get_session),
) -> Response:
    """Change the password, prove the second factor, and end every other session.

    Ending the others is the point of doing this from a signed-in session rather
    than a reset link: the session making the change keeps working, and every
    session it was not made from stops, so a stolen one stops with them.
    """
    auth_service.change_password(
        session,
        user=user,
        current_password=payload.current_password,
        new_password=payload.new_password,
        code=payload.code,
    )
    session_service.revoke_others(session, user_id=user.id, keep_session_id=session_id)
    return Response(status_code=204)


@router.get("/me", response_model=UserResponse)
def me(user: User = Depends(get_current_user)) -> UserResponse:
    """Return the signed-in user, which also proves the token works."""
    return UserResponse.model_validate(user)
