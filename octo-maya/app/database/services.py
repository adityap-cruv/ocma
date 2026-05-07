import logging
import re

from pymongo.asynchronous.collection import AsyncCollection
from pymongo import AsyncMongoClient
from .abc import AbstractMongoEntityManager
from config import DB_NAME

logger = logging.getLogger(__name__)


def _normalize_taxonomy_key(value: str | None) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().lower()

class MongoDB(AbstractMongoEntityManager):
    """
    Application-specific MongoDB Wrapper for Hydra.
    """
    def connect(self):
        # Override to use the specific DB_NAME from config
        client = AsyncMongoClient(self.uri)
        return client[DB_NAME]

    def setup_collections(self):
        self.capability: AsyncCollection = self.db["ai-capability"]
        self.agent: AsyncCollection = self.db["ai-agent"]
        self.capability_category: AsyncCollection = self.db["ai-capability-category"]
        self.capability_subcategory: AsyncCollection = self.db["ai-capability-subcategory"]
        self.contribution: AsyncCollection = self.db["ai-contribution"]
        self.llm_models: AsyncCollection = self.db["ai-models-filtered"]
        self.octo_head: AsyncCollection = self.db["ai-octo-head"]

    async def _backfill_category_normalized_titles(self):
        docs = await self.capability_category.find(
            {},
            {"_id": 1, "title": 1, "normalized_title": 1},
        ).to_list(length=100000)
        for doc in docs:
            normalized_title = _normalize_taxonomy_key(doc.get("title"))
            if doc.get("normalized_title") == normalized_title:
                continue
            await self._update_one(
                self.capability_category,
                {"_id": doc["_id"]},
                {"$set": {"normalized_title": normalized_title}},
            )

    async def _backfill_subcategory_normalized_titles(self):
        docs = await self.capability_subcategory.find(
            {},
            {"_id": 1, "title": 1, "normalized_title": 1},
        ).to_list(length=100000)
        for doc in docs:
            normalized_title = _normalize_taxonomy_key(doc.get("title"))
            if doc.get("normalized_title") == normalized_title:
                continue
            await self._update_one(
                self.capability_subcategory,
                {"_id": doc["_id"]},
                {"$set": {"normalized_title": normalized_title}},
            )

    async def ensure_indexes(self):
        await self.capability.create_index([("brand_id", 1), ("title", 1)])
        await self._backfill_category_normalized_titles()
        await self.capability_category.create_index(
            [("brand_id", 1), ("type", 1), ("normalized_title", 1)],
            unique=True,
        )
        await self._backfill_subcategory_normalized_titles()
        await self.capability_subcategory.create_index(
            [("brand_id", 1), ("category_id", 1), ("normalized_title", 1)],
            unique=True,
        )
        await self.agent.create_index([("brand_id", 1), ("name", 1)])
        await self.octo_head.create_index([("brand_id", 1)], unique=True)
