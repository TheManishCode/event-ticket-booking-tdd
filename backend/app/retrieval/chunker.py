import re

"""Split documents into overlapping chunks.

Overlap is not decoration: a policy sentence that straddles a boundary is lost
from both halves without it, and policy sentences are exactly where the answer
lives.
"""


def split(text: str, chunk_size: int = 480, overlap: int = 80) -> list[str]:
    """Deterministic fixed-width chunks with `overlap` characters of shared text."""
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    if overlap >= chunk_size:
        raise ValueError("overlap must be smaller than chunk_size")
    cleaned = " ".join(text.split())
    if len(cleaned) <= chunk_size:
        return [cleaned] if cleaned else []
    chunks: list[str] = []
    start = 0
    step = chunk_size - overlap
    while start < len(cleaned):
        chunks.append(cleaned[start : start + chunk_size])
        if start + chunk_size >= len(cleaned):
            break
        start += step
    return chunks


def split_sentences(text: str, max_chars: int = 120) -> list[str]:
    """Split on sentence boundaries, packing short sentences up to max_chars.

    Policy text is a list of rules, so the sentence is the natural unit: a
    citation can point at the rule that answers instead of at a paragraph that
    happens to contain it.
    """
    sentences = [
        sentence.strip() for sentence in re.split(r"(?<=[.!?])\s+", text.strip()) if sentence.strip()
    ]
    pieces: list[str] = []
    current = ""
    for sentence in sentences:
        if current and len(current) + 1 + len(sentence) > max_chars:
            pieces.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        pieces.append(current)
    return pieces
