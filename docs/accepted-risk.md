# Accepted risk

Findings this project knows about and has decided to live with, each with the
condition that would let it be closed. The point of the list is that an ignore
flag in CI has a reason a reviewer can check, and a date they can see it against.

## Vulnerabilities pip-audit is told to ignore

`pip-audit` runs on every push and fails the build on any finding. Two findings
are ignored by id in `.github/workflows/ci.yml`. Both are in `dnspython`, which
arrives through `email-validator`'s optional deliverability check.

| Advisory | Package | Why it is accepted | What would let us drop the flag |
|---|---|---|---|
| GHSA-45c3-73f7-pv4m | dnspython | The advisory names 2.9.0 and 2.9.2 as the fixed versions and neither exists on PyPI; the newest release is 2.8.0, so there is nothing to upgrade to. The affected code is DNS resolution. This API validates address syntax and never performs a deliverability lookup, so the code path is not reachable from any request. | A release that contains the fix. Then the flag goes and the version is raised. |
| GHSA-vvf4-9x63-8xvv | dnspython | Same package, same reason: no fixed release exists, and the affected path is not called here. | Same: a fixed release, then the flag goes. |

What would change this decision: any change that makes the API resolve DNS for an
address. If a deliverability or MX check is ever added, both rows stop being
accepted risk and become live findings.

## Not ignored, and deliberately not "fixed"

- The rate limiter is in-process (docs/improvements.md row 19). Two containers
  double every budget. A shared store is a new dependency and a new failure mode;
  the decision is recorded rather than half-built.
- The CSP allows `'unsafe-inline'` for styles (row 16), because the SPA ships
  inline style attributes.
- Registration does not require a verification email (row 17), so an address is
  not proven to belong to whoever registered it. Closing it needs a mail provider.
