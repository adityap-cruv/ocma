#!/usr/bin/env python3
import argparse
import json
import random
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from pymongo import MongoClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config import DB_NAME, MONGO_URL
from src.category.enums import CapabilityCategoryType


OWNERS = [
    "marketing-team",
    "growth-team",
    "support-team",
    "ops-team",
    "product-team",
]

CATEGORY_POOL = [
    CapabilityCategoryType.GOAL.value,
    CapabilityCategoryType.TASK.value,
]


def _build_dummy_capabilities(count: int) -> list[dict]:
    now = datetime.now(UTC)
    docs: list[dict] = []
    for i in range(1, count + 1):
        categories = list(CATEGORY_POOL)
        random.shuffle(categories)
        docs.append(
            {
                "title": f"Dummy Capability {i}",
                "owner": random.choice(OWNERS),
                "agents": random.randint(1, 8),
                "collab_communities": random.randint(1, 5),
                "knowledge_contributors": random.randint(2, 20),
                "categories": categories,
                "source_prompt": "dummy-seed-script",
                "source_model": "dummy-seed-script",
                "created_at": now,
                "updated_at": now,
            }
        )
    return docs


def _request_json(url: str) -> dict:
    req = urllib.request.Request(url=url, method="GET")
    with urllib.request.urlopen(req, timeout=30) as response:
        body = response.read().decode("utf-8")
        return json.loads(body)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Seed dummy capabilities and verify capability endpoints"
    )
    parser.add_argument(
        "--count",
        type=int,
        default=0,
        help="How many records to insert. If omitted, a random value between 10 and 15 is used.",
    )
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
        help="Backend base URL for API checks",
    )
    parser.add_argument(
        "--skip-api-check",
        action="store_true",
        help="Skip endpoint checks after seeding",
    )
    args = parser.parse_args()

    count = args.count if args.count > 0 else random.randint(10, 15)
    if count < 10 or count > 15:
        raise ValueError("count must be between 10 and 15")

    run_id = str(uuid4())
    docs = _build_dummy_capabilities(count)

    client = MongoClient(MONGO_URL)
    coll = client[DB_NAME]["ai-capability"]
    result = coll.insert_many(docs)
    inserted = len(result.inserted_ids)

    print(f"Inserted {inserted} dummy capabilities into {DB_NAME}.ai-capability")
    print(f"seed_run_id={run_id}")

    if args.skip_api_check:
        return

    categories_url = f"{args.base_url}/capabilities/categories"
    query = urllib.parse.urlencode(
        {
            "sort_by": "created_at",
            "sort_order": "desc",
            "title_contains": "Dummy Capability",
        }
    )
    filter_url = f"{args.base_url}/capabilities/filter?{query}"

    print(f"\nGET {categories_url}")
    try:
        categories_res = _request_json(categories_url)
        print(json.dumps(categories_res, indent=2))
    except urllib.error.HTTPError as exc:
        print(f"Categories API failed: {exc.code} {exc.reason}")
        print(exc.read().decode("utf-8", errors="replace"))
        return
    except Exception as exc:
        print(f"Categories API failed: {exc}")
        return

    print(f"\nGET {filter_url}")
    try:
        filter_res = _request_json(filter_url)
        print(json.dumps(filter_res, indent=2))
    except urllib.error.HTTPError as exc:
        print(f"Filter API failed: {exc.code} {exc.reason}")
        print(exc.read().decode("utf-8", errors="replace"))
    except Exception as exc:
        print(f"Filter API failed: {exc}")


if __name__ == "__main__":
    main()
