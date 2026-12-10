"""Ask a question about the policies or the event catalogue."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.core.rate_limit import public_rate_limit
from app.retrieval import service as retrieval
from app.schemas.ask import AskRequest, AskResponse, CitationResponse

router = APIRouter(tags=["ask"])


@router.post("/api/ask", response_model=AskResponse, dependencies=[Depends(public_rate_limit)])
def ask(payload: AskRequest, session: Session = Depends(get_session)) -> AskResponse:
    """Answer with citations, or say plainly that the corpus does not cover it.

    Public on purpose: the policies and the event catalogue are public, and the
    answer is a quotation from them rather than anything about a person. Rate
    limiting it is recorded in docs/improvements.md.
    """
    index = retrieval.build_index(session)
    result = retrieval.answer(index, payload.question)
    return AskResponse(
        answer=result.text,
        refused=result.refused,
        citations=[
            CitationResponse(
                source=citation.source,
                title=citation.title,
                snippet=citation.snippet,
                score=citation.score,
            )
            for citation in result.citations
        ],
    )
