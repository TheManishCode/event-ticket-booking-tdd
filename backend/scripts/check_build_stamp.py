"""Fail when the running image's stamp is absent, malformed, or not this commit.

The build already refuses to ship an image it cannot stamp. This is the other
half: a stamp that exists and lies is worse than no stamp, because everything
downstream trusts it and nothing checks it. Read `/version` from the running
stack and compare it with the commit being built.
"""

import argparse
import json
import re

SHA = re.compile(r"^[0-9a-f]{40}$")


def check(stamp: str, expect: str) -> str:
    """Return the sha when it is this build's commit, and stop the job when it is not."""
    try:
        body = json.loads(stamp)
    except ValueError:
        raise SystemExit(f"::error::the stamp is not JSON: {stamp[:120]!r}") from None
    sha = (body.get("sha") or "") if isinstance(body, dict) else ""
    if not SHA.match(str(sha)):
        raise SystemExit(f"::error::the image did not report a 40-character commit sha (got {sha!r})")
    if str(sha) != expect.strip().lower():
        raise SystemExit(f"::error::the image reports {sha}, but this build is {expect.strip()}")
    return str(sha)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stamp", required=True, help="the body of /version")
    parser.add_argument("--expect", required=True, help="the commit this build is")
    arguments = parser.parse_args()
    print(f"stamp ok: {check(arguments.stamp, arguments.expect)}")


if __name__ == "__main__":
    main()
