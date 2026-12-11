"""The cold start the README promises: one command, both halves of the app."""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _read(path: str) -> str:
    return (PROJECT_ROOT / path).read_text(encoding="utf-8")


def test_compose_starts_the_frontend_as_well_as_the_api() -> None:
    compose = _read("docker-compose.yml")

    assert "web:" in compose, "compose has no frontend service, so the documented URL would be dead"
    assert "./frontend" in compose
    assert "5173:80" in compose, "the documented port must be published"


def test_the_frontend_image_serves_the_spa_and_proxies_the_api() -> None:
    dockerfile = _read("frontend/Dockerfile")
    nginx = _read("frontend/nginx.conf")

    assert "npm run build" in dockerfile
    assert "proxy_pass http://api:8000" in nginx
    assert "try_files $uri $uri/ /index.html" in nginx


def test_compose_waits_for_the_api_to_be_healthy_before_serving_the_spa() -> None:
    compose = _read("docker-compose.yml")

    assert "condition: service_healthy" in compose
    assert "/health" in compose


def test_the_frontend_test_script_ci_calls_actually_exists() -> None:
    """CI ran `npm test` against a package.json with no test script, and went red."""
    import json

    scripts = json.loads(_read("frontend/package.json"))["scripts"]
    workflow = _read(".github/workflows/ci.yml")

    assert "test" in scripts, "package.json has no test script"
    assert "npm test" in workflow


def test_every_ignored_advisory_has_a_written_reason() -> None:
    """An ignore flag with no reason is indistinguishable from a mistake.

    The reason belongs in docs/accepted-risk.md, which is the document that owns
    it, rather than in a comment in the workflow: a test that pins the prose of a
    comment turns red the next time somebody improves the prose, which is a bad
    test rather than a strict one. So this reads the advisory ids out of the
    workflow and insists each one appears in the document with reasoning beside
    it, and that the workflow points at the document at all.
    """
    import re

    workflow = _read(".github/workflows/ci.yml")
    ignored = set(re.findall(r"--ignore-vuln\s+([A-Za-z0-9-]+)", workflow))
    risk = _read("docs/accepted-risk.md")

    assert "docs/accepted-risk.md" in workflow, "the workflow must say where the reasons live"
    for advisory in sorted(ignored):
        # The id has to be in a line that carries a reason, not a bare list of
        # ids: a table row with an id and nothing else is the thing this is for.
        lines = [line for line in risk.splitlines() if advisory in line]
        assert lines, f"{advisory} is ignored in CI and not written down in docs/accepted-risk.md"
        assert any(len(line.strip()) > 120 for line in lines), (
            f"{advisory} is ignored in CI and listed without a reason"
        )
