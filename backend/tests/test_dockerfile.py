"""The image builds from the repository root, so its COPY paths have to agree.

The single-origin deploy depends on one image containing both the API and the
built SPA, which means the build context is the repository root rather than
`backend/`. A Dockerfile that copies `app/` while the context is the root builds
nothing, and the failure only shows up in CI or at deploy time. This reads the
COPY instructions and checks every source path exists where the context says it
should, so the mismatch fails in the suite instead.
"""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = REPO_ROOT / "backend" / "Dockerfile"

# One context for the whole file, and it is the repository root: the frontend
# stage needs `frontend/`, and a second context for the same file cannot exist.
COPY = re.compile(r"^COPY\s+(?P<flags>(?:--\S+\s+)*)(?P<rest>.+)$")


def copy_sources() -> list[tuple[str, str]]:
    """Every (source, stage) pair that reads from the build context."""
    pairs: list[tuple[str, str]] = []
    for line in DOCKERFILE.read_text(encoding="utf-8").splitlines():
        match = COPY.match(line.strip())
        if not match or "--from=" in match.group("flags"):
            continue
        parts = match.group("rest").split()
        # The last token is the destination; everything before it is a source.
        for source in parts[:-1]:
            pairs.append((source, line.strip()))
    return pairs


def test_every_copy_source_exists_in_the_repository_root() -> None:
    missing = [source for source, _ in copy_sources() if not (REPO_ROOT / source).exists()]

    assert not missing, f"the build context is the repository root, but these do not exist there: {missing}"


def test_the_frontend_is_built_inside_the_image() -> None:
    """The single origin depends on the image serving the SPA, not on a sidecar."""
    text = DOCKERFILE.read_text(encoding="utf-8")

    assert "FROM node:" in text
    assert "npm run build" in text
    assert "FRONTEND_DIST=/app/static" in text


def test_compose_builds_that_dockerfile_from_the_root() -> None:
    compose = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")

    assert "context: ." in compose
    assert "dockerfile: backend/Dockerfile" in compose
