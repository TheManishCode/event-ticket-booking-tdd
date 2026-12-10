"""Question and answer shapes for the retrieval endpoint."""

from pydantic import BaseModel, Field, field_validator


class AskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=200)

    @field_validator("question")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("question must contain something other than spaces")
        return value.strip()


class CitationResponse(BaseModel):
    source: str
    title: str
    snippet: str
    score: float


class AskResponse(BaseModel):
    answer: str
    refused: bool
    citations: list[CitationResponse]
