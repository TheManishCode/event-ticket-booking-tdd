# Session 2: frontend, then a security pass

Recorded from the assistant's own session logs. Two instructions arrived during
this session and are quoted as they were given.

## Instruction, part 1

Two new standing instructions for the rest of this build. Both apply to the kata
and to anything else you build for him.

1. Continuous improvement while building. Keep a running log in the repo,
   `docs/improvements.md`, with three columns of thought: what you spotted,
   whether you applied it or deferred it, and why. Apply only what is cheap and
   cannot destabilise what already works. Anything that risks the Sunday deadline
   gets written down, not built. This log doubles as craft-round material, so
   write it like an engineer explaining a judgement, not a wish list.

2. Security is a scoring axis, not an afterthought. He says Incubyte emphasises
   client security, so first check what their own assessment docs and FAQ actually
   say about it and target that, rather than assuming. Then do the research pass
   properly and build the parts that hold up.

The ground I would cover, all cited and current rather than remembered: OWASP
ASVS as the checklist, OWASP API Security Top 10 with API1 broken object level
authorisation as the one that maps directly onto booking ownership and admin-only
event mutation, the JWT best current practice RFC for algorithm handling and
expiry, NIST SP 800-63B on password handling, and Argon2id parameters per its
RFC. Then the concrete items: auth rate limiting and lockout to blunt credential
stuffing, no user enumeration on register or login, tokens with short expiry and
a refresh path, security headers, strict CORS, parameterised queries everywhere,
Pydantic validation on every input, secrets out of the repo with a `.env.example`
instead, a non-root container, dependency scanning in CI, and logs that never
carry passwords or tokens.

Every applied item needs a test or a CI check proving it, otherwise it does not
count as done. Anything that would cost more than a few hours goes into
`docs/improvements.md` with its risk stated, not into the code.

Report the security decisions as one milestone with the sources.

## Output, part 1

Frontend first, still test-first:

1. `chore: React, TypeScript and Tailwind frontend with a jsdom test harness`.
2. `test: booking rules and the states an event card and booking list must show`,
   then `feat: booking rules, event cards, the booking dialog and the booking
   list`. The Book button and the Cancel action share one predicate module, so
   the UI cannot offer an action the API will reject.
3. `feat: event, booking, sign-in and administration screens behind a router`.

Security, against the documents rather than memory:

- Read the assessment, FAQ and job description first. Finding reported: the
  assessment asks for token-based authentication and the ownership rules, and
  says nothing else about security; the FAQ has no security content. The
  hardening was built because it is correct, not because a rubric names it.
- Sources fetched and used: OWASP ASVS 5.0, OWASP API Security Top 10 2023
  (API1, API2, API5), RFC 8725, NIST SP 800-63B-4, RFC 9106.
- `test: the security behaviour the API has to show` then `feat: authentication
  hardening, response headers, CORS allowlist and CI scanning`.
- `docs: improvement log with what was applied and what was deferred, and why`.
- `test: the client refreshes an expired access token once and replays the
  request` then `feat: silent session refresh on the client`.
- `test: fifteen characters is the password floor, not eight` then `feat: fifteen
  character passwords and pinned Argon2id parameters`.

## What the session got wrong, and what caught it

The seeded demo accounts used `@kata.local`, a reserved name the API's own email
validation rejects. The seed wrote them straight to the database, so nothing
failed until someone tried to sign in as the demo user against a live server.
Fixed in `fix: seeded demo accounts use a domain the API's own validation
accepts`, and `tests/test_seed.py` now signs in as every account the README
documents.

One commit was also amended after a type error in the client was caught by the
build, before it left the machine.
