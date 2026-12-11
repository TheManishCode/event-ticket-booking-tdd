"""Application settings, loaded from the environment."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

MINIMUM_JWT_SECRET_LENGTH = 32
DEVELOPMENT_SECRET = "development-only-secret-not-for-production"
KNOWN_PLACEHOLDER_SECRETS = {
    "",
    DEVELOPMENT_SECRET,
    "change-me-in-env",
    "replace-with-a-random-string-of-at-least-32-characters",
}


class Settings(BaseSettings):
    """Runtime configuration.

    Values come from environment variables (or a local .env file). Secrets have
    no usable production default: `assert_startable` refuses to boot production
    with a placeholder or a short signing key.
    """

    model_config = SettingsConfigDict(env_file=".env", env_prefix="", extra="ignore")

    environment: str = "development"
    # Empty means "decide from the environment": DEBUG in development, INFO
    # everywhere else. An operator sets LOG_LEVEL to change it.
    log_level: str = ""
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/booking"
    jwt_secret: str = DEVELOPMENT_SECRET
    # The key that signed tokens before the current one, kept only while a
    # rotation is in flight. Tokens name their key in a kid header, so the old key
    # can verify what it signed without signing anything new. Empty means no
    # rotation is in progress.
    jwt_secret_previous: str = ""
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 15
    refresh_token_minutes: int = 60 * 24 * 7
    # The refresh token is carried in an HttpOnly cookie, so a reload can find it
    # and no script on the page can read it. The cookie is scoped to the auth
    # paths and is only ever read by refresh and logout.
    refresh_cookie_name: str = "refresh_token"
    # The largest request body this API will read. Every real payload is a few
    # kilobytes; anything past this is not a customer, it is a bill.
    max_request_body_bytes: int = 262144
    # SameSite=Lax is the right answer for a single origin. "none" is only for a
    # split origin, and Safari blocks a third-party cookie outright, which would
    # sign an iPhone visitor out on every reload.
    refresh_cookie_samesite: str = "lax"
    # Unset means "decide from the environment": Secure everywhere but development.
    refresh_cookie_secure: bool | None = None
    refresh_cookie_domain: str = ""
    cors_origins: str = ""
    # The built frontend, served by this app so the browser sees one origin. Empty
    # means this process serves the API only, which is what the tests and the Vite
    # dev server want.
    frontend_dist: str = ""
    auth_max_attempts: int = 10
    auth_attempt_window_seconds: int = 300
    # Every answer from the reset endpoint is held until this much time has
    # passed, so a stopwatch cannot tell whether the address had an account.
    auth_response_floor_ms: int = 350
    # Demo only, off by default, and refused outright in production. With this on,
    # the logging mail backend writes the body of every message, which is the only
    # way a person can complete a password reset on a host with no mail provider:
    # the link never leaves the app and the token is stored as a digest. The name
    # says what it is for so nobody can mistake it for a mail setting.
    demo_only_log_mail_bodies: bool = False
    # A wrong password never locks an account: guessing by a stranger must not
    # cost the owner their sign-in. Repeated failures against one address slow
    # that address down, and a generous failure budget answers 429 once an
    # address is clearly guessing. A correct password always gets in.
    login_backoff_after: int = 5
    login_backoff_step_seconds: float = 0.25
    login_backoff_max_seconds: float = 3.0
    login_address_max_failures: int = 50
    login_address_window_seconds: int = 600
    # On by default: seats are reserved while the customer checks out, so two
    # people cannot both reach a payment step for the same last seat.
    # Where the app is reached from, for the links in its mail. A reset link is
    # useless if it points at a host the person cannot open.
    app_base_url: str = "http://localhost:5173"
    # The name an authenticator app shows beside the code. Change it and existing
    # enrolments keep working: it is a label, not part of the secret.
    mfa_issuer: str = "Kata"
    hold_enabled: bool = True
    # How long a checkout hold lives. Ten minutes is long enough to type card
    # details and short enough that an abandoned cart returns the seats.
    hold_ttl_minutes: float = 10.0
    # How long a hold is kept alive while a payment is being taken. Longer than a
    # card authorisation takes, short enough that an abandoned checkout still
    # returns the seats.
    payment_window_minutes: float = 5.0
    # Which provider to charge through. "none" keeps the honest unconfigured
    # behaviour: seats are free to hold and nothing is charged. "simulated" is
    # the demo provider, which runs the real code path and moves no money.
    payment_provider: str = "simulated"
    # The key the simulated provider signs its webhooks with. This is not a
    # credential and is in the repository on purpose: it protects an endpoint
    # that moves no money, and a fresh clone should be able to run the whole
    # loop. A real provider's secret belongs in the environment, never here.
    payment_webhook_secret: str = "demo-webhook-not-a-secret"
    # The in-process backstop that returns seats from holds nobody comes back to.
    # Reads reap too; this covers a store nobody is looking at. Off in tests.
    reaper_enabled: bool = True
    reaper_interval_seconds: float = 60.0
    # 32 bytes, base64url. Empty in development so a fresh clone starts; the
    # production guard refuses to boot without it.
    ticket_link_key: str = ""
    ticket_link_key_previous: str = ""
    ticket_link_minutes: int = 60 * 24 * 7
    # Public endpoints do work per call, so they are metered per caller address.
    # One order is a real order: the dialog and the API agree on this number.
    max_tickets_per_booking: int = 20
    # One account cannot corner an event by ordering twenty seats a hundred
    # times: the cap is per account per event, across orders and live holds.
    max_tickets_per_account_per_event: int = 20
    # The booking write path is metered per caller too, so a script cannot spin
    # the seat counter or the idempotency table.
    booking_rate_limit_requests: int = 30
    booking_rate_limit_window_seconds: int = 60
    # The passwords already in a leak corpus are refused even when they are long,
    # which is the part a common-password list cannot do. k-anonymity: only the
    # first five characters of the hash leave this process. On by default; the two
    # knobs below turn it off and bound how long a sign-up waits for it.
    breach_check_enabled: bool = True
    breach_check_timeout_seconds: float = 2.0
    public_rate_limit_requests: int = 30
    public_rate_limit_window_seconds: int = 60
    # Addresses whose X-Forwarded-For header is believed: a proxy on the compose
    # network, Render's edge, a local reverse proxy. A public peer is never
    # trusted, so a header it sends cannot move it into another caller's budget.
    trusted_proxies: str = "127.0.0.0/8,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16,::1/128"
    # The header the platform in front of this app sets with the real client, and
    # the ranges that platform publishes. The header is believed only when the
    # nearest hop is one of those ranges, because a header is only worth as much
    # as the proxy that wrote it: a client can write one too.
    edge_ip_header: str = "cf-connecting-ip"
    # A snapshot, and snapshots go stale: Cloudflare publishes the current list at
    # https://www.cloudflare.com/ips-v4 and https://www.cloudflare.com/ips-v6. When
    # it changes, set EDGE_IP_RANGES to the new list rather than editing this line.
    # A stale list shows up as a caller= value in the reset log line that is an
    # edge address instead of a client one, which is exactly how this bug looked.
    edge_ip_ranges: str = (
        "173.245.48.0/20,103.21.244.0/22,103.22.200.0/22,103.31.4.0/22,141.101.64.0/18,"
        "108.162.192.0/18,190.93.240.0/20,188.114.96.0/20,197.234.240.0/22,198.41.128.0/17,"
        "162.158.0.0/15,104.16.0.0/13,104.24.0.0/14,172.64.0.0/13,131.0.72.0/22,"
        "2400:cb00::/32,2606:4700::/32,2803:f800::/32,2405:b500::/32,2405:8100::/32,"
        "2a06:98c0::/29,2c0f:f248::/32"
    )
    # A request whose caller cannot be told apart is metered against one shared
    # budget rather than let through unmetered. This multiple of the per-caller
    # limit is what keeps that shared budget from refusing everybody at once.
    unattributed_limit_multiple: int = 10

    @property
    def resolved_log_level(self) -> str:
        """What the process logs at when nothing else says otherwise."""
        if self.log_level:
            return self.log_level.upper()
        return "DEBUG" if self.environment.lower() == "development" else "INFO"

    @property
    def docs_enabled(self) -> bool:
        """Interactive API docs are a development tool, not a public map of the API."""
        return self.environment.lower() == "development"

    @property
    def refresh_cookie_secure_effective(self) -> bool:
        """A cookie without Secure must never leave the machine in production."""
        if self.refresh_cookie_secure is not None:
            return self.refresh_cookie_secure
        return self.environment.lower() not in {"development", "test", "testing", "local"}

    @property
    def refresh_cookie_name_effective(self) -> str:
        """The cookie's name on the wire, carrying the __Secure- prefix when it is Secure.

        The prefix is not decoration: a browser refuses a __Secure- cookie that
        arrives without Secure, and refuses one that is set from a non-HTTPS
        origin. That turns "we meant to set Secure and did not" into a cookie the
        browser drops instead of a session that silently downgrades. It is only
        used when the cookie is actually Secure, because a local http run would
        otherwise set a cookie no browser keeps.
        """
        if self.refresh_cookie_secure_effective and not self.refresh_cookie_name.startswith("__Secure-"):
            return f"__Secure-{self.refresh_cookie_name}"
        return self.refresh_cookie_name

    @property
    def cors_origin_list(self) -> list[str]:
        """The explicit browser origins allowed to call the API, from a comma-separated list."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def assert_startable(self) -> None:
        """Refuse to start a production or demo process with a guessable signing key.

        Demo keeps every production guard. It is a demonstration host that a
        stranger can reach, not a development machine, so the only thing it
        permits is the mail-log switch: the reset link has to be readable in the
        log there because there is no mail provider to deliver it.
        """
        environment = self.environment.lower()
        if environment not in {"production", "demo"}:
            return
        if self.jwt_secret in KNOWN_PLACEHOLDER_SECRETS or len(self.jwt_secret) < MINIMUM_JWT_SECRET_LENGTH:
            raise RuntimeError(
                "JWT_SECRET must be a random string of at least "
                f"{MINIMUM_JWT_SECRET_LENGTH} characters when ENVIRONMENT is production or demo."
            )
        if not self.ticket_link_key:
            raise RuntimeError("TICKET_LINK_KEY must be set when ENVIRONMENT is production or demo.")
        if self.demo_only_log_mail_bodies and environment != "demo":
            raise RuntimeError(
                "DEMO_ONLY_LOG_MAIL_BODIES writes the body of every message, including "
                "password reset links, to the log. Only ENVIRONMENT=demo may set it."
            )


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings instance."""
    return Settings()
