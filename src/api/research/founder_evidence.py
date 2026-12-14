"""Validate founder CSVs and scope their vector operations to one owner and run."""

from uuid import UUID

from src.api.research.evidence import ResearchUnavailable


def founder_filter(run_id: UUID, user_id: UUID) -> list[dict]:
    """Return the vector filter that scopes founder data to one run and owner."""
    return [
        {"key": "source", "match": {"value": "founder"}},
        {"key": "run_id", "match": {"value": str(run_id)}},
        {"key": "user_id", "match": {"value": str(user_id)}},
    ]


def delete_founder_vectors(run_id: UUID, user_id: UUID) -> None:
    """Remove one owner's run vectors or raise ResearchUnavailable."""
    from .research_providers import ProviderHttpError, qdrant_settings, request_json

    base, key = qdrant_settings()
    try:
        reply = request_json(f"{base}/points/delete?wait=true", {"api-key": key}, method="POST",
                             body={"filter": {"must": founder_filter(run_id, user_id)}})
    except ProviderHttpError as exc:
        if exc.status == 404:
            # A run can fail before the collection exists.
            return
        raise
    result = reply.get("result")
    if not isinstance(result, dict) or result.get("status") != "completed":
        raise ResearchUnavailable()
