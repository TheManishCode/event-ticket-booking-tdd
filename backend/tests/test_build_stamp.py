"""The build stamp: which commit this process is, taken from the build itself."""

import json
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.core import build_info
from scripts import write_build_info

SHA = "c81dda707f375a3e98c0c4dab3edff8ab6353e5f"


def _moment(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def test_the_stamp_is_written_from_a_full_sha(tmp_path) -> None:
    out = tmp_path / "build_info.json"

    write_build_info.write_stamp(SHA, out)

    stamp = json.loads(out.read_text())
    assert stamp["sha"] == SHA
    assert len(stamp["sha"]) == 40
    assert _moment(stamp["built_at"]).tzinfo is not None


@pytest.mark.parametrize("sha", ["", "   ", "abc1234", SHA[:39] + "z", None])
def test_a_blank_or_short_sha_stops_the_build(tmp_path, sha) -> None:
    out = tmp_path / "build_info.json"

    with pytest.raises(SystemExit) as raised:
        write_build_info.write_stamp(sha, out)

    assert "refusing to build" in str(raised.value)
    assert not out.exists()


def test_the_sha_is_read_out_of_the_source_that_was_built(tmp_path) -> None:
    git = tmp_path / ".git"
    (git / "refs" / "heads").mkdir(parents=True)
    (git / "HEAD").write_text("ref: refs/heads/main\n")
    (git / "refs" / "heads" / "main").write_text(SHA + "\n")
    assert write_build_info.read_head_sha(tmp_path) == SHA

    # A clone that stores the ref packed has to yield the commit too.
    (git / "refs" / "heads" / "main").unlink()
    (git / "packed-refs").write_text(f"# pack-refs with: peeled fully-peeled sorted\n{SHA} refs/heads/main\n")
    assert write_build_info.read_head_sha(tmp_path) == SHA


def test_a_checkout_with_no_commit_stops_the_build(tmp_path) -> None:
    with pytest.raises(SystemExit):
        write_build_info.read_head_sha(tmp_path)


def test_a_build_context_with_no_git_still_stamps_the_commit(tmp_path, monkeypatch) -> None:
    """The shape that broke the deploy: a context with no .git, and the host's variable.

    The build never sees a checkout, so the commit has to come from the build
    environment. This is the test that would have caught the Dockerfile that
    copied a `.git` directory that is not there.
    """
    context = tmp_path / "context"
    context.mkdir()
    assert not (context / ".git").exists()
    monkeypatch.setenv("RENDER_GIT_COMMIT", SHA)

    out = tmp_path / "build_info.json"
    stamp = write_build_info.write_stamp(write_build_info.resolve_sha(None, context), out)

    assert stamp["sha"] == SHA
    assert json.loads(out.read_text())["sha"] == SHA


def test_a_build_with_no_commit_anywhere_stops(tmp_path, monkeypatch) -> None:
    for name in ("BUILD_SHA", "RENDER_GIT_COMMIT", "GIT_COMMIT", "SOURCE_VERSION"):
        monkeypatch.delenv(name, raising=False)
    context = tmp_path / "context"
    context.mkdir()

    with pytest.raises(SystemExit) as raised:
        write_build_info.resolve_sha(None, context)

    assert "refusing to build" in str(raised.value)


def test_the_ci_variable_wins_over_a_checkout(tmp_path, monkeypatch) -> None:
    """Our own CI passes BUILD_SHA, and it is used as given."""
    monkeypatch.setenv("BUILD_SHA", SHA)
    monkeypatch.setenv("RENDER_GIT_COMMIT", "0" * 40)

    assert write_build_info.resolve_sha(None, tmp_path) == SHA


def test_the_endpoint_reports_the_stamp_that_was_baked_in(monkeypatch, client: TestClient) -> None:
    monkeypatch.setattr(
        "app.main.read_build_stamp", lambda: {"sha": SHA, "built_at": "2026-12-11T00:20:00Z"}
    )

    body = client.get("/version").json()

    assert body["sha"] == SHA
    assert len(body["sha"]) == 40
    assert _moment(body["built_at"]) == _moment("2026-12-11T00:20:00Z")


def test_the_reader_never_invents_a_stamp(tmp_path) -> None:
    absent = tmp_path / "build_info.json"
    assert build_info.read_build_stamp(absent) == {"sha": None, "built_at": None}

    absent.write_text(json.dumps({"built_at": "2026-12-11T00:20:00Z"}))
    assert build_info.read_build_stamp(absent)["sha"] is None

    good = tmp_path / "good.json"
    good.write_text(json.dumps({"sha": SHA, "built_at": "2026-12-11T00:20:00Z"}))
    assert build_info.read_build_stamp(good)["sha"] == SHA
