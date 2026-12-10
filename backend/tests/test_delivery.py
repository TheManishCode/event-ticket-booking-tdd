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


def test_the_dependency_audit_narrowing_is_explicit_and_justified() -> None:
    """Any ignored advisory must be named, so nobody widens the audit by accident."""
    workflow = _read(".github/workflows/ci.yml")

    if "--ignore-vuln" in workflow:
        assert "no released fix" in workflow, "the audit narrowing needs its reason next to it"
