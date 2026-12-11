"""Bake the commit a build came from into the image.

Run at build time. The sha comes from the source that is being built, and the
file it writes ships inside the image, so a running process cannot claim a commit
it was not built from and there is no variable an operator can set. If the sha is
missing or is not a full commit sha, this exits non-zero and the build stops
rather than shipping an image that cannot say what it is.
"""

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

SHA_LENGTH = 40
HEX = set("0123456789abcdef")
REFUSAL = (
    "build stamp: no full 40-character commit sha was available at build time; "
    "refusing to build an image that cannot say which commit it is"
)


def validate(sha: str | None) -> str:
    """Accept only a full lowercase commit sha, and stop the build on anything else."""
    cleaned = (sha or "").strip().lower()
    if len(cleaned) != SHA_LENGTH or any(character not in HEX for character in cleaned):
        raise SystemExit(REFUSAL)
    return cleaned


def resolve_sha(explicit: str | None, repo: Path) -> str:
    """The commit this build is, from the build environment rather than from the image.

    In order: a value the build passed explicitly, then the variables the build
    platforms set (`BUILD_SHA` from our own CI, `RENDER_GIT_COMMIT` from the host),
    then a checkout's `.git` for a local build. A build context usually has no
    `.git` at all, which is why the environment comes first. Nothing is invented:
    if none of these is a full commit sha, this raises and the build stops.
    """
    if explicit is not None:
        return validate(explicit)
    for name in ("BUILD_SHA", "RENDER_GIT_COMMIT", "GIT_COMMIT", "SOURCE_VERSION"):
        value = os.environ.get(name)
        if value:
            return validate(value)
    return validate(read_head_sha(repo))


def read_head_sha(repo: Path) -> str:
    """Read the commit out of a checkout without needing the git binary in the image."""
    git = Path(repo) / ".git"
    try:
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        raise SystemExit(REFUSAL) from None
    if not head.startswith("ref: "):
        return head
    ref = head[len("ref: "):].strip()
    loose = git / ref
    if loose.is_file():
        return loose.read_text(encoding="utf-8").strip()
    packed = git / "packed-refs"
    if packed.is_file():
        for line in packed.read_text(encoding="utf-8").splitlines():
            if line.startswith(("#", "^")):
                continue
            parts = line.split()
            if len(parts) == 2 and parts[1] == ref:
                return parts[0]
    raise SystemExit(REFUSAL)


def write_stamp(sha: str | None, out: Path) -> dict:
    """Validate the sha and write the stamp. Nothing is written when the sha is bad."""
    stamp = {
        "sha": validate(sha),
        "built_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
    }
    Path(out).write_text(json.dumps(stamp, indent=2) + "\n", encoding="utf-8")
    return stamp


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".", help="checkout to read the commit from, when it has one")
    parser.add_argument(
        "--sha",
        default=None,
        help="commit sha, when the build already knows it; an empty value is a failure, not a fallback",
    )
    parser.add_argument("--out", required=True, help="where to write the stamp")
    arguments = parser.parse_args()
    # An explicit sha is used as given, so a blank one fails here instead of
    # quietly falling back to something else.
    sha = resolve_sha(arguments.sha, Path(arguments.repo))
    stamp = write_stamp(sha, Path(arguments.out))
    print(f"build stamp: sha={stamp['sha']} built_at={stamp['built_at']}")


if __name__ == "__main__":
    main()
