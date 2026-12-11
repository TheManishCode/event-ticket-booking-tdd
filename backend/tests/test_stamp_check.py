"""The running image must report the commit it was built from, and the check must fail when it does not."""

import pytest

from scripts.check_build_stamp import check

SHA = "faec15b8b5b85f0a1e68b2d8f87323b5523900fa"
OTHER = "9c4baf7cc5c700dc00946cd051c435992f264137"


def test_the_stamp_that_matches_this_build_passes() -> None:
    assert check(f'{{"sha": "{SHA}", "built_at": "2026-12-11T00:44:00Z"}}', SHA) == SHA


def test_a_stamp_from_another_commit_fails() -> None:
    with pytest.raises(SystemExit) as raised:
        check(f'{{"sha": "{OTHER}"}}', SHA)

    assert "but this build is" in str(raised.value)


def test_a_missing_sha_fails() -> None:
    with pytest.raises(SystemExit) as raised:
        check('{"built_at": "2026-12-11T00:44:00Z"}', SHA)

    assert "40-character" in str(raised.value)


def test_a_short_sha_fails() -> None:
    with pytest.raises(SystemExit):
        check(f'{{"sha": "{SHA[:7]}"}}', SHA)


def test_a_body_that_is_not_json_fails() -> None:
    with pytest.raises(SystemExit) as raised:
        check("<!doctype html><h1>Not Found</h1>", SHA)

    assert "not JSON" in str(raised.value)
