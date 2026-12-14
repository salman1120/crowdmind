"""Compare vector-only and hybrid retrieval on pre-labelled synthetic reviews."""

import json
import os
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv

from src.api.research.hybrid_search import BM25, CANDIDATE_LIMIT, EVIDENCE_LIMIT, chunk_corpus, source_ref
from src.api.research.evidence import MAX_REVIEW_BYTES, clean_comment
from src.api.schemas.evidence import Comment
from src.api.research.research_providers import RERANK_MODEL, LiveResearch, cloudflare_model_url, embed_texts

FIXTURE = Path(__file__).resolve().parents[1] / "tests/api/fixtures/hybrid_precision.json"
BASELINE_MIN_SIMILARITY = 0.58


def cosine(left: list[float], right: list[float]) -> float:
    dot = sum(x * y for x, y in zip(left, right, strict=True))
    norm = (sum(x * x for x in left) * sum(y * y for y in right)) ** 0.5
    return dot / norm


class InMemoryVectorResearch(LiveResearch):
    """Use exact cosine on the small evaluation corpus instead of writing to Qdrant."""

    def __init__(self, account: str, token: str, category: str, chunks: list[Comment],
                 query_vectors: dict[str, list[float]]) -> None:
        self.run_id = uuid4()
        self.rerank_url = cloudflare_model_url(account, RERANK_MODEL)
        self.cloudflare_token = token
        self.category = category
        self.comments = {chunk.ref: chunk for chunk in chunks}
        self.keyword_index = BM25(self.comments)
        self.query_vectors = query_vectors
        self.vectors = dict(zip(self.comments, embed_texts(
            cloudflare_model_url(account), token, [chunk.text for chunk in chunks],
        ), strict=True))

    def vector_rankings(self, queries: list[str]) -> list[list[str]]:
        return [
            [key for key, _score in vector_order(self.query_vectors[query], self.vectors)[:CANDIDATE_LIMIT]]
            for query in queries
        ]


def vector_order(query: list[float], vectors: dict[str, list[float]]) -> list[tuple[str, float]]:
    return sorted(((key, cosine(query, vector)) for key, vector in vectors.items()),
                  key=lambda hit: (-hit[1], hit[0]))


def main() -> None:
    load_dotenv("src/api/.env")
    account = os.environ["CLOUDFLARE_ACCOUNT_ID"]
    token = os.environ["CLOUDFLARE_API_TOKEN"]
    embedding_url = cloudflare_model_url(account)
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    before_hits = after_hits = before_returned = after_returned = 0
    for category, texts in data["corpora"].items():
        queries = [row for row in data["queries"] if row["category"] == category]
        query_texts = [row["query"] for row in queries] + [category]
        query_vectors = dict(zip(query_texts, embed_texts(embedding_url, token, query_texts), strict=True))
        before_vectors = dict(zip(texts, embed_texts(
            embedding_url, token, [clean_comment(text) for text in texts.values()],
        ), strict=True))
        comments = [Comment(key, clean_comment(text, max_bytes=MAX_REVIEW_BYTES),
                            "https://www.youtube.com/watch?v=Fixture0001") for key, text in texts.items()]
        hybrid = InMemoryVectorResearch(account, token, category, chunk_corpus(comments), query_vectors)
        for row in queries:
            query = row["query"]
            relevant = set(row["relevant"])
            baseline = [key for key, score in vector_order(query_vectors[query], before_vectors)[:EVIDENCE_LIMIT]
                        if score >= BASELINE_MIN_SIMILARITY]
            improved = [source_ref(comment) for comment in hybrid.retrieve([query])[0]]
            hits_before, hits_after = len(relevant.intersection(baseline)), len(relevant.intersection(improved))
            before_hits += hits_before
            after_hits += hits_after
            before_returned += len(baseline)
            after_returned += len(improved)
            print(f"{row['id']} {hits_before}/5 {hits_after}/5 returned={len(baseline)}/{len(improved)}", flush=True)
    slots = EVIDENCE_LIMIT * len(data["queries"])
    print(f"Total {before_hits}/{slots} vs {after_hits}/{slots}; returned {before_returned} vs {after_returned}")


if __name__ == "__main__":
    main()
