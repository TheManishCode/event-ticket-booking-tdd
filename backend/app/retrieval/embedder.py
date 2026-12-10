"""A local, deterministic embedder with no model download and no hosted key.

This is the hashing trick over word unigrams and bigrams: every term is hashed to
a bucket and added with a sign, then the vector is L2-normalised. It is a real
embedding in the sense that matters here, cosine similarity between texts, and it
runs anywhere with no network, no model file and no API key.

What it cannot do is generalise to words that never appear in the corpus. A
sentence-transformer (the one in the author's earlier project, all-MiniLM-L6-v2)
handles paraphrase far better. `Embedder` is the seam for that: swap the
implementation, keep the index, the citations and the eval.
"""

import hashlib
import math
import re

DIMENSIONS = 512
_TOKEN = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    words = _TOKEN.findall(text.lower())
    bigrams = [f"{first}_{second}" for first, second in zip(words, words[1:], strict=False)]
    return words + bigrams


def _bucket(term: str) -> tuple[int, float]:
    digest = hashlib.blake2b(term.encode("utf-8"), digest_size=8).digest()
    value = int.from_bytes(digest, "big")
    return value % DIMENSIONS, 1.0 if (value >> 63) & 1 else -1.0


def embed(text: str) -> tuple[float, ...]:
    """A normalised vector for the text. Same input, same vector, always."""
    vector = [0.0] * DIMENSIONS
    for term in tokenize(text):
        index, sign = _bucket(term)
        vector[index] += sign
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0:
        return tuple(vector)
    return tuple(value / norm for value in vector)


def cosine(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    """Cosine similarity of two already-normalised vectors."""
    return sum(a * b for a, b in zip(left, right, strict=True))
