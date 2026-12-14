"""Isolated, credential-backed research smoke checks for use from the repo root."""

import argparse
import os
from pathlib import Path
from time import time
from uuid import uuid4

from dotenv import load_dotenv

from src.api.research.evidence import FIXTURES, ResearchUnavailable
from src.api.research.research_providers import (
    ProviderHttpError,
    cloudflare_model_url,
    embed_texts,
    prepare_collection,
    request_json,
)

from src.api.research.youtube_source import youtube_video_threads

CATEGORY = "tiffin and home food delivery"


def required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Set {name} before running this mode.")
    return value


def fetch_only() -> None:
    counts = [
        len(threads) for _, threads in youtube_video_threads(
            CATEGORY, required("YOUTUBE_API_KEY"), include_text=False
        )
    ]
    print(f"Videos: {len(counts)}")
    for number, count in enumerate(counts, 1):
        print(f"Video {number}: {count} comments")


def synthetic_index() -> None:
    account = required("CLOUDFLARE_ACCOUNT_ID")
    token = required("CLOUDFLARE_API_TOKEN")
    qdrant_url = required("QDRANT_URL").rstrip("/")
    if not qdrant_url.startswith("https://"):
        raise RuntimeError("QDRANT_URL must use HTTPS.")
    key = required("QDRANT_API_KEY")
    base = f"{qdrant_url}/collections/crowdmind_research_smoke_v1"
    headers = {"api-key": key}

    run_id = str(uuid4())
    fixtures = [sentence for group in FIXTURES.values() for sentence in group]
    vectors = embed_texts(
        cloudflare_model_url(account), token, [*fixtures, "tiffin delivery cost and budget"]
    )
    points = [
        {
            "id": str(uuid4()), "vector": vector,
            "payload": {
                "run_id": run_id, "category": "synthetic-smoke", "created_at": int(time()),
            },
        }
        for vector in vectors[:-1]
    ]
    run_filter = {"must": [{"key": "run_id", "match": {"value": run_id}}]}
    prepare_collection(base, key)
    try:
        request_json(f"{base}/points?wait=true", headers, method="PUT", body={"points": points})
        response = request_json(f"{base}/points/query", headers, method="POST", body={
            "query": vectors[-1], "filter": run_filter, "limit": 3,
            "with_payload": False, "with_vector": False,
        })
        matches = response.get("result", {}).get("points", [])
        point_ids = {point["id"] for point in points}
        match_ids = {point.get("id") for point in matches}
        if len(matches) != 3 or len(match_ids) != 3 or not match_ids <= point_ids:
            raise RuntimeError("Expected three points belonging to the smoke run.")
        print(f"Run {run_id}: indexed {len(points)} fixtures and retrieved {len(matches)} points.")
    finally:
        request_json(f"{base}/points/delete?wait=true", headers, method="POST", body={
            "filter": run_filter,
        })
        counted = request_json(f"{base}/points/count", headers, method="POST", body={
            "filter": run_filter, "exact": True,
        })
        count = counted.get("result", {}).get("count")
        if count != 0:
            raise RuntimeError(f"Could not verify point cleanup for run {run_id}.")
        print(f"Run {run_id}: remaining points = 0.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--fetch-only", action="store_true")
    modes.add_argument("--synthetic-index", action="store_true")
    args = parser.parse_args()

    load_dotenv(Path(__file__).resolve().parents[1] / "src/api/.env", override=False)
    os.environ["AI_MODE"] = "mock"
    try:
        if args.fetch_only:
            fetch_only()
        else:
            synthetic_index()
    except ProviderHttpError as exc:
        parser.exit(1, f"Provider request failed (HTTP {exc.status}).\n")
    except ResearchUnavailable:
        parser.exit(1, "Provider could not complete the smoke check.\n")
    except RuntimeError as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
