"""The one thing every counter path has to prove: the row outlives the request.

A counter written in the request's session and only flushed looks correct in a
test and is gone on the host, because the request answers by raising or by
returning without ever committing, and the session closes and rolls back. That
fault has now been found twice in this codebase, so it is checked in one place
and asked of every path rather than written out four times.
"""

from sqlalchemy import text


def count_rows(engine) -> int:
    """Rows in the counter table, read on a fresh connection: only committed ones count."""
    with engine.connect() as connection:
        return connection.execute(text("SELECT count(*) FROM rate_limit_hits")).scalar_one()


def assert_the_count_survives(engine, request_fn, *, rows: int) -> None:
    """Make the request, then check its count is still there afterwards.

    `rows` is how many counters that request is expected to spend: one for a
    per-caller budget, two when the path also counts something the request names.
    """
    before = count_rows(engine)
    request_fn()
    after = count_rows(engine)
    assert after - before == rows, (
        f"the request spent {rows} counters but {after - before} survived it; "
        "a count that is only flushed is rolled back when the session closes"
    )
