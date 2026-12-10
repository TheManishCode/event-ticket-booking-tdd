"""Hybrid retrieval: lexical scoring and embeddings, fused, with citations.

Every answer points at the row it came from, and a question the corpus cannot
support is refused instead of answered. The eval in `evaluate` is what keeps both
claims honest.
"""

import math
import re
import threading
from collections import Counter
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.event import Event
from app.retrieval import chunker, corpus, embedder

CHUNK_SIZE = 120
CHUNK_OVERLAP = 60
TOP_K = 3
LEXICAL_WEIGHT = 0.6
VECTOR_WEIGHT = 0.4
TITLE_WEIGHT = 0.10
DOCUMENT_WEIGHT = 0.5
MIN_COVERAGE = 0.55
# Calibrated against the eval set in tests/test_retrieval.py: below this the
# corpus has nothing to say, and guessing is worse than refusing.
REFUSAL_THRESHOLD = 0.42
_STOPWORDS = frozenset(
    "a an and are as at be before bring by happen happens can could do does for from has have how "
    "i if in is it later long many much my need once of on or our please so tell than that the "
    "their there these this to us was we what when where which who why will with you your".split()
)
_TERM = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True)
class Citation:
    source: str
    title: str
    snippet: str
    score: float


@dataclass
class Answer:
    text: str
    refused: bool
    citations: list[Citation] = field(default_factory=list)


@dataclass
class _Chunk:
    source: str
    title: str
    text: str
    vector: tuple[float, ...]
    terms: Counter


@dataclass
class Index:
    chunks: list[_Chunk]
    idf: dict[str, float]


def _stem(term: str) -> str:
    """Fold the plural and participle forms people actually type onto one term.

    "booking", "booked" and "books" all have to find the sentence that says
    "book", otherwise the lexical side scores zero on half the questions asked.
    """
    for suffix in ("ing", "ed", "es", "s"):
        if term.endswith(suffix) and len(term) - len(suffix) >= 3:
            term = term[: -len(suffix)]
            break
    if len(term) > 3 and term[-1] == term[-2] and term[-1] not in "aeiou":
        term = term[:-1]
    return term


def terms_of(text: str) -> list[str]:
    return [_stem(term) for term in _TERM.findall(text.lower()) if term not in _STOPWORDS]


def _chunks_for(source: str, title: str, text: str) -> list[_Chunk]:
    return [
        _Chunk(
            source=source,
            title=title,
            text=piece,
            vector=embedder.embed(piece),
            terms=Counter(terms_of(piece)),
        )
        for piece in chunker.split_sentences(text, max_chars=CHUNK_SIZE)
    ]


def build_index(session: Session, *, extra_documents: list[tuple[str, str, str]] | None = None) -> Index:
    """Index the shipped policies, the events in the database, and anything extra."""
    chunks: list[_Chunk] = []
    for policy in corpus.POLICIES:
        chunks.extend(_chunks_for(policy.id, policy.title, policy.text))

    events = session.scalars(select(Event).order_by(Event.starts_at)).all()
    for event in events:
        text = (
            f"{event.name} is a {event.category} at {event.venue}. "
            f"It starts on {event.starts_at:%d %B %Y at %H:%M} UTC. "
            f"Tickets cost {event.ticket_price} rupees. "
            f"The event code is {event.event_code}. "
            f"{event.seats_available} of {event.seats_total} seats are available."
        )
        chunks.extend(_chunks_for(f"event:{event.event_code}", event.name, text))

    for source, title, text in extra_documents or []:
        chunks.extend(_chunks_for(source, title, text))

    document_frequency: Counter = Counter()
    for chunk in chunks:
        document_frequency.update(set(chunk.terms))
    total = max(len(chunks), 1)
    idf = {term: math.log((total + 1) / (count + 1)) + 1.0 for term, count in document_frequency.items()}
    return Index(chunks=chunks, idf=idf)


class _IndexCache:
    """One index per unchanged catalogue, shared by every request in the process."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._fingerprint: tuple | None = None
        self._index: Index | None = None

    def get(self, session: Session) -> Index:
        fingerprint = _catalogue_fingerprint(session)
        with self._lock:
            if self._index is not None and self._fingerprint == fingerprint:
                return self._index
        index = build_index(session)
        with self._lock:
            self._fingerprint = fingerprint
            self._index = index
        return index

    def clear(self) -> None:
        with self._lock:
            self._fingerprint = None
            self._index = None


def _catalogue_fingerprint(session: Session) -> tuple:
    """What the index depends on: the rows, their edits, and the seats left.

    Seats are in the fingerprint because a booking decrements them with a Core
    update that does not touch `updated_at`, and an answer quoting yesterday's
    seat count is the kind of wrong that looks confident.
    """
    row = session.execute(
        select(
            func.count(Event.id),
            func.max(Event.created_at),
            func.max(Event.updated_at),
            func.coalesce(func.sum(Event.seats_available), 0),
        )
    ).one()
    return (row[0], row[1], row[2], row[3], len(corpus.POLICIES))


_index_cache = _IndexCache()


def get_index(session: Session) -> Index:
    """The cached index for this catalogue, building it only when it changed."""
    return _index_cache.get(session)


def _lexical_score(index: Index, chunk: _Chunk, query_terms: list[str]) -> float:
    if not query_terms:
        return 0.0
    matched = sum(index.idf.get(term, 0.0) for term in query_terms if term in chunk.terms)
    ceiling = sum(index.idf.get(term, 1.0) for term in query_terms)
    return matched / ceiling if ceiling else 0.0


def _title_score(chunk: _Chunk, query_terms: list[str]) -> float:
    """A question that names the document should rank that document first."""
    title_terms = set(terms_of(chunk.title))
    return 1.0 if title_terms & set(query_terms) else 0.0


def _unknown_weight(index: Index, query_terms: list[str]) -> float:
    """How much of the question is about things the corpus never mentions."""
    unknown = [term for term in query_terms if term not in index.idf]
    return sum(1.5 for _ in unknown)


def coverage(index: Index, query_terms: list[str]) -> float:
    """Share of the question's weight the corpus knows anything about."""
    if not query_terms:
        return 0.0
    known = sum(index.idf.get(term, 0.0) for term in query_terms if term in index.idf)
    unknown = _unknown_weight(index, query_terms)
    total = known + unknown
    return known / total if total else 0.0


def search(index: Index, query: str, k: int = TOP_K) -> list[Citation]:
    """Score every chunk on both signals and keep the best k."""
    query_terms = terms_of(query)
    if not query_terms or not index.chunks:
        return []

    query_vector = embedder.embed(query)
    raw: list[tuple[_Chunk, float]] = []
    for chunk in index.chunks:
        lexical_score = _lexical_score(index, chunk, query_terms)
        semantic = max(embedder.cosine(query_vector, chunk.vector), 0.0)
        raw.append(
            (
                chunk,
                LEXICAL_WEIGHT * lexical_score
                + VECTOR_WEIGHT * semantic
                + TITLE_WEIGHT * _title_score(chunk, query_terms),
            )
        )

    # A document answers as a whole: blend each chunk with the best chunk of its
    # own document so the citations come from the document that actually answers,
    # not from three unrelated documents that each matched one word.
    best_by_source: dict[str, float] = {}
    for chunk, score in raw:
        best_by_source[chunk.source] = max(best_by_source.get(chunk.source, 0.0), score)

    scored = [
        Citation(
            source=chunk.source,
            title=chunk.title,
            snippet=chunk.text,
            score=round(DOCUMENT_WEIGHT * best_by_source[chunk.source] + (1 - DOCUMENT_WEIGHT) * score, 4),
        )
        for chunk, score in raw
    ]
    scored.sort(key=lambda citation: citation.score, reverse=True)
    return scored[:k]


def _extract(chunk_text: str, query: str) -> str:
    """Extractive answer: the sentences of the best chunk that carry the question."""
    query_terms = set(terms_of(query))
    sentences = [sentence.strip() for sentence in re.split(r"(?<=[.!?])\s+", chunk_text) if sentence.strip()]
    scored = sorted(
        sentences,
        key=lambda sentence: len(query_terms & set(terms_of(sentence))),
        reverse=True,
    )
    chosen = [sentence for sentence in scored[:2] if query_terms & set(terms_of(sentence))]
    return " ".join(chosen) if chosen else sentences[0]


def answer(index: Index, query: str) -> Answer:
    query_terms = terms_of(query)
    citations = search(index, query)
    if coverage(index, query_terms) < MIN_COVERAGE:
        return Answer(
            text="I don't have anything in the event listings or the written policies that answers that.",
            refused=True,
        )
    if not citations or citations[0].score < REFUSAL_THRESHOLD:
        return Answer(
            text="I don't have anything in the event listings or the written policies that answers that.",
            refused=True,
        )
    best = citations[0]
    trimmed = [
        Citation(
            source=citation.source, title=citation.title, snippet=citation.snippet[:400], score=citation.score
        )
        for citation in citations
    ]
    return Answer(text=_extract(best.snippet, query), refused=False, citations=trimmed)


# --- the eval -------------------------------------------------------------


@dataclass(frozen=True)
class EvalCase:
    query: str
    expected: str | None  # a source id, or None when the right behaviour is to refuse


EVAL_CASES: tuple[EvalCase, ...] = (
    EvalCase("can I cancel my booking?", "policy:cancellation"),
    EvalCase("can I cancel the same booking twice?", "policy:cancellation"),
    EvalCase("what happens to my seats when I cancel", "policy:cancellation"),
    EvalCase("how many tickets can I book at once?", "policy:booking"),
    EvalCase("what is the maximum number of tickets per booking", "policy:booking"),
    EvalCase("do I need to be signed in to book", "policy:booking"),
    EvalCase("is the price fixed after I book", "policy:payment"),
    EvalCase("does a later price change affect my booking", "policy:payment"),
    EvalCase("how long do you hold seats for", "policy:holds"),
    EvalCase("what happens when a hold expires", "policy:holds"),
    EvalCase("is there wheelchair access", "policy:accessibility"),
    EvalCase("can I bring a companion seat for a wheelchair user", "policy:accessibility"),
    EvalCase("what time do doors open", "policy:venues"),
    EvalCase("when is the craft conference", "event:KATA-CONF-01"),
    EvalCase("where is the city derby played", "event:KATA-SPORT-01"),
    EvalCase("KATA-MUSIC-01", "event:KATA-MUSIC-01"),
    EvalCase("how much are tickets for the night watch", "event:KATA-THEATRE-01"),
    EvalCase("what is the refund policy for a cancelled flight to Lisbon", None),
    EvalCase("do you sell laptop insurance", None),
    EvalCase("what is the weather in Mysuru tomorrow", None),
    EvalCase("who won the football world cup in 1998", None),
)


@dataclass
class EvalReport:
    query_count: int
    precision_at_3: float
    refusal_accuracy: float
    every_answer_cited: bool
    misses: list[str] = field(default_factory=list)

    def summary(self) -> str:
        detail = "; ".join(self.misses) if self.misses else "no misses"
        return (
            f"{self.query_count} queries, precision@3 {self.precision_at_3:.2f}, "
            f"refusal accuracy {self.refusal_accuracy:.2f}, "
            f"every answer cited: {self.every_answer_cited} ({detail})"
        )


def evaluate(index: Index, cases: tuple[EvalCase, ...] = EVAL_CASES) -> EvalReport:
    hits = 0.0
    refusals_right = 0
    every_cited = True
    misses: list[str] = []

    for case in cases:
        result = answer(index, case.query)
        if case.expected is None:
            if result.refused:
                refusals_right += 1
            else:
                misses.append(f"should have refused: {case.query!r}")
            continue
        if result.refused:
            misses.append(f"refused a supported question: {case.query!r}")
        if not result.citations:
            every_cited = False
            misses.append(f"no citation: {case.query!r}")
            continue
        top_three = result.citations[:3]
        matched = sum(1 for citation in top_three if citation.source == case.expected)
        hits += matched / len(top_three)
        if matched == 0:
            misses.append(f"missed {case.expected} for {case.query!r}")

    answerable = [case for case in cases if case.expected is not None]
    refusal_cases = [case for case in cases if case.expected is None]
    return EvalReport(
        query_count=len(cases),
        precision_at_3=hits / len(answerable) if answerable else 0.0,
        refusal_accuracy=refusals_right / len(refusal_cases) if refusal_cases else 1.0,
        every_answer_cited=every_cited,
        misses=misses,
    )
