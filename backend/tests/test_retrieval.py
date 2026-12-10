"""Hybrid retrieval over the policies and the event catalogue.

The eval at the bottom is the point: a retrieval layer without one is a demo.
It runs in the suite, so a change that makes retrieval worse fails CI rather
than being noticed by a person.
"""

from datetime import datetime, timedelta, timezone

import pytest

from app.retrieval import chunker, embedder, service


def test_a_long_document_is_split_into_overlapping_chunks() -> None:
    text = " ".join(f"sentence-{index}" for index in range(200))

    chunks = chunker.split(text, chunk_size=80, overlap=16)

    assert len(chunks) > 1
    assert all(len(chunk) <= 80 for chunk in chunks)
    # Consecutive chunks share text, so a fact spanning a boundary is not lost.
    assert chunks[0][-16:] in chunks[1]


def test_chunk_ids_are_stable_across_runs() -> None:
    first = chunker.split("the same document every time", chunk_size=10, overlap=2)
    second = chunker.split("the same document every time", chunk_size=10, overlap=2)

    assert first == second


def test_the_embedder_is_deterministic_and_normalised() -> None:
    vector_a = embedder.embed("cancel a booking before the event starts")
    vector_b = embedder.embed("cancel a booking before the event starts")

    assert vector_a == vector_b
    norm = sum(value * value for value in vector_a) ** 0.5
    assert abs(norm - 1.0) < 1e-6


def test_similar_text_scores_higher_than_unrelated_text() -> None:
    near = embedder.cosine(
        embedder.embed("cancel booking event start"),
        embedder.embed("cancel a booking before the event starts"),
    )
    far = embedder.cosine(
        embedder.embed("cancel booking event start"), embedder.embed("wheelchair access ramp entrance")
    )

    assert near > far


@pytest.fixture
def corpus(client, db_session) -> service.Index:
    """The shipped policies plus a handful of real event rows.

    Events are rows, not fixtures in a file, so the index is built the way the
    application builds it: read the catalogue, then index what is there.
    """
    from decimal import Decimal

    from app.models.event import Event

    now = datetime.now(timezone.utc)
    rows = [
        ("KATA-MUSIC-01", "Kata Live: Strings and Synths", "Bengaluru", "concert", 3, "899.00"),
        ("KATA-CONF-01", "Craft Conference 2027", "Bengaluru", "conference", 21, "2499.00"),
        ("KATA-SPORT-01", "City Derby", "Mysuru", "sports", 9, "599.00"),
        ("KATA-THEATRE-01", "The Night Watch", "Mysuru", "theatre", 14, "349.00"),
        ("KATA-MUSIC-02", "Unplugged Rooftop", "Bengaluru", "concert", 30, "1299.00"),
    ]
    for code, name, venue, category, days, price in rows:
        db_session.add(
            Event(
                event_code=code,
                name=name,
                venue=venue,
                category=category,
                starts_at=now + timedelta(days=days),
                ticket_price=Decimal(price),
                seats_total=100,
                seats_available=100,
            )
        )
    db_session.commit()
    return service.build_index(db_session, extra_documents=[])


def test_a_policy_question_returns_the_policy_with_a_citation(corpus) -> None:
    answer = service.answer(corpus, "can I cancel my booking?")

    assert answer.refused is False
    assert answer.citations
    assert answer.citations[0].source.startswith("policy:")
    assert "cancel" in answer.text.lower()


def test_an_event_question_returns_the_event_row(corpus) -> None:
    answer = service.answer(corpus, "when is the craft conference?")

    assert answer.refused is False
    assert any(citation.source.startswith("event:") for citation in answer.citations)


def test_a_question_with_no_evidence_is_refused_rather_than_guessed(corpus) -> None:
    answer = service.answer(corpus, "what is the refund policy for a cancelled flight to Lisbon?")

    assert answer.refused is True
    assert answer.citations == []
    assert "don't have" in answer.text.lower() or "do not have" in answer.text.lower()


def test_hybrid_search_keeps_a_lexical_hit_the_vector_side_would_miss(corpus) -> None:
    """A rare exact token must survive fusion; that is why the lexical side exists."""
    answer = service.answer(corpus, "KATA-MUSIC-01")

    assert answer.refused is False
    assert any("KATA-MUSIC-01" in citation.snippet for citation in answer.citations)


# --- the eval gate --------------------------------------------------------


def test_the_eval_set_meets_its_precision_and_refusal_thresholds(corpus) -> None:
    report = service.evaluate(corpus)

    assert report.query_count >= 20
    assert report.precision_at_3 >= 0.80, report.summary()
    assert report.refusal_accuracy >= 0.90, report.summary()
    assert report.every_answer_cited, report.summary()


def test_no_policy_answer_names_an_internal_flag() -> None:
    """A customer's answer must not read like a config file.

    "When the hold feature is enabled" tells a visitor about a flag they cannot
    see and makes the answer conditional on something outside their world.
    """
    from app.retrieval.corpus import POLICIES

    for policy in POLICIES:
        lowered = policy.text.lower()
        for word in ("enabled", "feature flag", "environment variable", "config"):
            assert word not in lowered, f"{policy.title!r} leaks {word!r}"
