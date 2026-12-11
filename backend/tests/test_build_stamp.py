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
