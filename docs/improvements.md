# Improvement log

A running record of what I noticed while building, what I changed, and what I
deliberately left alone. The rule I held myself to: apply anything cheap that
cannot destabilise working code, write everything else down with its risk
attached. Nothing here is a wish list; each deferred row says what could go
wrong and what it would take to close.

Entries are in the order I hit them.

| # | What I spotted | Applied / Deferred | Why |
|---|---|---|---|
| 1 | Two users booking the last seats at the same instant can both pass a "seats available" read and oversell the event. | Applied | The decrement is a single conditional `UPDATE ... WHERE seats_available >= :tickets` in the database, and a `CHECK (seats_available >= 0)` constraint sits underneath it. Concurrency tests drive two sessions at the same row and assert exactly one wins. An application-level lock would have been easier to read and wrong under more than one process. |
| 2 | A retried booking (flaky network, double-tapped button) would take a second set of seats. | Applied | `POST /book` accepts an `Idempotency-Key`; the same key from the same user returns the original booking instead of booking again. A unique index on `(user_id, idempotency_key)` makes the guarantee a database fact rather than a service-layer convention. |
| 3 | Cancelling twice would return the seats twice, inflating inventory. | Applied | Cancellation is a conditional update from `confirmed` to `cancelled`, so the second attempt finds nothing to change and answers 409. The seat return happens in the same transaction. |
| 4 | A booking's total price recomputed from the event on read would silently change when an admin edits the ticket price. | Applied | `unit_price` and `total_price` are stored on the booking at booking time, and the cancel path does not touch them. The booking record is a record of what was agreed. |
| 5 | Admin-only routes were protected by the dependency but nothing proved a normal user gets 403 rather than 404 or a silent success. | Applied | Explicit tests per admin route assert 403 for a signed-in non-admin and 401 for anonymous. Cheap, and it is the check that would rot first. |
| 6 | `POST /api/bookings/:id/cancel` with another user's booking id could leak whether that booking exists. | Applied | Cancelling someone else's booking answers 404, identical to an unknown id, so the endpoint cannot be used to enumerate booking ids. Tested from a second user's token. |
| 7 | Access tokens lived for an hour with no way to get a new one, so a stolen token stayed useful for the rest of the hour. | Applied | Access tokens are 15 minutes; refresh tokens are a separate `type` claim and cannot be used as bearer credentials. A refresh token presented to `/api/me` is rejected, which is the token-confusion case the JWT BCP warns about. |
| 8 | Sign-in had no attempt limit, so a password list could be replayed at full speed. | Applied | A sliding-window limiter counts failures per client address and per email address, answers 429 with `Retry-After`, and clears on success. Tests cover the block, the block covering a correct password while the window is open, and the counter clearing after a real sign-in. |
| 9 | An unknown email and a wrong password answered identically, but the unknown-email path returned faster because it skipped Argon2. | Applied | The unknown-email path verifies against a real dummy hash before failing, so the two paths cost the same. A test asserts the two responses are byte-identical. |
| 10 | The JWT decode call trusted whatever `alg` the token carried. | Applied | The algorithm is pinned to the configured one and the decode requires `exp`, `iat`, `sub` and `type`. Tests cover a token signed with a different HMAC algorithm, an expired token, and a token with no expiry claim. |
| 11 | A production process would happily start with the placeholder signing secret from the example file. | Applied | `assert_startable()` refuses production with a placeholder or a secret under 32 characters, and a test asserts the refusal. |
| 12 | Responses carried no security headers, so a browser could frame the API or sniff a content type. | Applied | One middleware adds nosniff, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, a permissions policy, COOP and a CSP with `frame-ancestors 'none'`. Auth responses are `no-store`, and HSTS is added only when the request arrived over TLS rather than on plain HTTP where it would be meaningless. |
| 13 | CORS with a wildcard would let any page call the API with credentials. | Applied | CORS is an explicit comma-separated allowlist in configuration, empty by default, which means same-origin only. Tests assert an allowed origin is echoed and an unlisted one gets no grant. |
| 14 | The container ran as root. | Applied | The image creates a system account, copies the app owned by it, and drops to `USER app` before the entrypoint. A test parses the Dockerfile so the property fails loudly if it is removed. |
| 15 | Dependencies could drift into a known-vulnerable version with nothing noticing. | Applied | CI runs `pip-audit` against the pinned backend requirements and `npm audit --audit-level=high` for the frontend, in addition to ruff, the migration and both test suites. |
| 16 | The CSP has to allow `'unsafe-inline'` for styles because the SPA ships inline style attributes. | Deferred | Closing it means nonces on every styled element, which fights the Tailwind build for no meaningful gain in a kata. Risk: a style-injection path could exfiltrate through CSS. Small, and stated here rather than hidden. |
| 17 | Registration tells a caller that an email is already taken, which is an enumeration channel. | Deferred | Without a verification email there is no honest way to accept the registration silently: the user would be told the account exists and then be unable to sign in, with nothing to explain it. The mitigation in place is the register rate limit and uniform login failures. Closing it properly needs email verification plus a generic "check your inbox" response, which is more than a few hours and risks the deadline. |
| 18 | Refresh tokens are stateless, so signing out or rotating one does not invalidate the old one before it expires. | Deferred | Needs server-side token state: a `jti` denylist or a per-user token version column with a migration. Risk: a stolen refresh token stays usable for up to seven days. Shortening the refresh lifetime is the cheap hedge if this ever ships. |
| 19 | The rate limiter is in-process, so two API containers double the effective attempt budget. | Deferred | A shared store (Redis) is a new dependency and a new failure mode. For a single-container kata the in-process limiter is correct and honest; the note is here so nobody assumes it scales as written. |
| 20 | Rate limiting keys on the socket peer address, so behind a proxy every caller looks like the proxy. | Deferred | Trusting `X-Forwarded-For` without a configured trusted proxy is worse than not trusting it, because a client can forge the header. Needs a configured proxy list, which needs a real deployment to test against. |
| 21 | Passwords were accepted at eight characters, including `password`. | Partly applied | NIST SP 800-63B-4 requires fifteen characters for a single-factor password and forbids composition rules, so the floor moved to fifteen and the form says so. The blocklist of common and breached passwords is deferred: it needs a data source and a check on both registration and password change. Risk: someone registers `passwordpassword`. |
| 22 | The frontend keeps the access token in memory only, so a page reload signs the user out. | Applied | Deliberate: `localStorage` would expose the token to any script on the origin. The cost is a reload, which is acceptable for a demo and is the safer side of the tradeoff. |
| 23 | A refresh token in memory plus a 15-minute access token means the session silently dies mid-task. | Applied | The client retries once through `/api/auth/refresh` on a 401 and stores the rotated token; a timer refreshes shortly before expiry. Tested at the client level with a mocked 401 followed by a successful retry. |
| 24 | Search accepts unbounded text parameters and an unbounded page of results. | Deferred | Every filter is length-capped and the result set is small in this domain. Real risk arrives with a large catalogue: needs pagination and a cap. Recorded, not built. |
| 25 | Error responses include the failing field names from Pydantic. | Applied | Kept on purpose: the alternative is a user who cannot tell why a form was rejected. No stack traces or SQLAlchemy errors reach the client; the error envelope carries a stable code and a message. |
| 26 | The Argon2 parameters were whatever the library default happened to be. | Applied | RFC 9106's second recommended option is now pinned explicitly: Argon2id, t=3, p=4 lanes, 64 MiB, 16-byte salt, 32-byte tag. A library upgrade cannot silently weaken the hash. |
| 27 | Request bodies have no size limit at the server layer. | Deferred | Uvicorn and the reverse proxy are where this belongs in a real deployment. The schemas cap every field length, which bounds the damage from a large but well-formed body. |
| 29 | `docker compose up` started only the database and the API, while the README pointed the reviewer at a frontend port nothing served. | Applied | A web service builds the SPA and serves it through nginx with `/api` proxied to the API, so one command gives the app the README describes. Found by cloning the public repo and following the README literally, which is the check I should have run before the first bundle. |
| 30 | The container command ran migrations but never the seed, so the documented demo logins failed on a fresh start. | Applied | The command now seeds after migrating, and a check asserts the container command contains it. |
| 28 | The seeded demo accounts used `@kata.local`, which the API's own email validation rejects, so the documented logins could never sign in. Found by trying to sign in as the demo user against a live server, not by reading the code. | Applied | The addresses moved to `kata.dev` and a test now registers and signs in as every account the README documents, so the demo path cannot rot again. |

## What would matter in production, and what is only interesting

The deferred rows split cleanly. If this ever ran for real users, these are the
ones that would come back:

- 18 (stateless refresh tokens): no revocation means a stolen token is good for a week. Token state, or a much shorter refresh lifetime.
- 19 and 20 (in-process limiter, socket address only): the throttle stops working the moment there are two containers or a proxy in front. Shared store plus a configured trusted-proxy list.
- 17 (registration enumeration): needs verification email. Not hard, but it is a feature, not a hardening pass.
- 21 (password blocklist): the cheapest real gain left. A breached-password list is a data file and a check on two endpoints.
- 24 and 27 (unbounded search, no body limit): only bites at scale, and belongs partly at the proxy.

Interesting rather than important for this project:

- 16 (CSP `'unsafe-inline'` for styles): worth closing if the app ever renders third-party content, otherwise noise.
- 26 (Argon2 parameters): already pinned to the RFC's second option; the remaining work is a tuning exercise, not a risk.
- 22 and 23 (token in memory, silent refresh): deliberate choices for a demo. A production app would want the same shape plus a server-side session list.