"""Bounded chunking and ranking for the live category corpus."""

import math
import re
from collections import Counter
from dataclasses import replace

from src.api.research.evidence import MAX_COMMENT_BYTES
from src.api.schemas.evidence import Comment

CHUNK_OVERLAP_BYTES = 60
MAX_CHUNKS_PER_BATCH = 170
CANDIDATE_LIMIT = 20
EVIDENCE_LIMIT = 5
MIN_RELEVANT_SOURCES = 3
RRF_CONSTANT = 60
MIN_RERANK_SCORE = 0.01


def chunk_review(review: Comment) -> list[Comment]:
    """Split a review into bounded excerpts for hybrid search."""
    raw = review.text.encode()
    chunks: list[Comment] = []
    start = 0
    while start < len(raw):
        end = min(len(raw), start + MAX_COMMENT_BYTES)
        if end < len(raw):
            boundary = raw.rfind(b" ", start + MAX_COMMENT_BYTES // 2, end)
            if boundary != -1:
                end = boundary
        text = raw[start:end].decode(errors="ignore").strip()
        if text:
            ref = review.ref if not chunks else f"{review.ref}.{len(chunks) + 1}"
            chunks.append(replace(review, ref=ref, text=text, parent_ref=review.parent_ref or review.ref))
        if end == len(raw):
            break
        start = end - CHUNK_OVERLAP_BYTES
        boundary = raw.find(b" ", start, end)
        if boundary != -1:
            start = boundary + 1
    return chunks


def chunk_corpus(reviews: list[Comment]) -> list[Comment]:
    """Expand the supplied reviews into bounded searchable excerpts."""
    groups = [parts for review in reviews if (parts := chunk_review(review))]
    # Give every source a first chunk before filling the remaining embedding budget.
    return [chunk for layer in range(max(map(len, groups), default=0))
            for group in groups for chunk in group[layer:layer + 1]][:MAX_CHUNKS_PER_BATCH]


def source_ref(comment: Comment) -> str:
    """Return the parent evidence reference for a retrieved excerpt."""
    return comment.parent_ref or comment.ref


def tokens(text: str) -> list[str]:
    """Tokenize the supplied text for lexical retrieval."""
    return re.findall(r"[^\W_]+", text.casefold())


class BM25:
    """Rank corpus excerpts by lexical relevance to a search query."""
    def __init__(self, documents: dict[str, Comment]) -> None:
        self.frequencies = {key: Counter(tokens(comment.text)) for key, comment in documents.items()}
        self.lengths = {key: freq.total() for key, freq in self.frequencies.items()}
        self.average_length = sum(self.lengths.values()) / max(1, len(documents)) or 1
        self.document_frequency = Counter(term for freq in self.frequencies.values() for term in freq)

    def rank(self, query: str, limit: int = CANDIDATE_LIMIT) -> list[str]:
        """Return the lexical ranking for the query against the indexed corpus."""
        terms = set(tokens(query))
        size = len(self.frequencies)
        weights = {
            term: math.log1p((size - self.document_frequency[term] + 0.5) /
                             (self.document_frequency[term] + 0.5))
            for term in sorted(terms)
        }
        scores: dict[str, float] = {}
        for key, frequencies in self.frequencies.items():
            normalization = 1.5 * (0.25 + 0.75 * self.lengths[key] / self.average_length)
            score = sum(weight * 2.5 * count / (count + normalization)
                        for term, weight in weights.items() if (count := frequencies[term]))
            if score:
                scores[key] = score
        return sorted(scores, key=lambda key: (-scores[key], key))[:limit]


def fuse_rankings(keyword: list[str], vector: list[str], limit: int = CANDIDATE_LIMIT) -> list[str]:
    """Combine semantic and lexical rankings into one candidate order."""
    scores: dict[str, float] = {}
    for ranking in (keyword, vector):
        for rank, key in enumerate(dict.fromkeys(ranking), 1):
            scores[key] = scores.get(key, 0.0) + 1 / (RRF_CONSTANT + rank)
    return sorted(scores, key=lambda key: (-scores[key], key))[:limit]


def choose_sources(candidates: list[Comment], ranking: list[tuple[int, float]], limit: int) -> list[Comment]:
    """Select distinct parent sources from ranked excerpts within the limit."""
    result = []
    seen = set()
    for index, score in sorted(ranking, key=lambda hit: (-hit[1], hit[0])):
        comment = candidates[index]
        parent = source_ref(comment)
        if score >= MIN_RERANK_SCORE and parent not in seen:
            seen.add(parent)
            result.append(replace(comment, similarity=score))
    return result[:limit]


def add_broader_sources(specific: list[Comment], broad: list[Comment], limit: int) -> list[Comment]:
    """Fill a thin excerpt pool from broader results while preserving source diversity."""
    chosen = {source_ref(comment): comment for comment in specific}
    for comment in broad:
        chosen.setdefault(source_ref(comment), comment)
    return list(chosen.values())[:limit]
