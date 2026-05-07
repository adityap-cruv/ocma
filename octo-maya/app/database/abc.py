from abc import ABC, abstractmethod
from datetime import UTC, datetime
from typing import Dict

from pymongo import AsyncMongoClient
from pymongo.asynchronous.collection import AsyncCollection
from pymongo.asynchronous.database import AsyncDatabase


class AbstractMongoEntityManager(ABC):

    def __init__(self):
        """Initialize the OrchestratorMongoDB class."""
        self.db = None

    @abstractmethod
    def setup_collections(self): ...

    def setup(self, secrets):
        """Set up the MongoDB attributes."""
        self.uri = secrets["MONGODB_URI"]
        self.db = self.connect()
        self.setup_collections()

    def connect(self) -> AsyncDatabase:
        """Return the Database object from the URI."""
        client = AsyncMongoClient(self.uri)
        # Use the default database specified in the URI. This avoids
        # accidentally treating a MongoClient as a Database elsewhere.
        return client.get_default_database()

    def _add_default_insert_fields(self, document: Dict):
        """Add created_at and updated_at timestamps to the document if they are not already present."""
        now = datetime.now(UTC)
        document.setdefault("created_at", now)
        document.setdefault("updated_at", now)

        if isinstance(document["created_at"], str):
            document["created_at"] = datetime.fromisoformat(document["created_at"])
        if isinstance(document["updated_at"], str):
            document["updated_at"] = datetime.fromisoformat(document["updated_at"])

        return document

    async def _insert_one(self, coll: AsyncCollection, document: Dict):
        """Wrapper for insert_one that adds created_at and updated_at timestamps.
        If the document already contains these keys, they will not be overwritten.
        """
        document = self._add_default_insert_fields(document)
        return await coll.insert_one(document)

    def _add_modify_update_fields(self, update: Dict, upsert: bool = False):
        """Add updated_at to the update document."""
        now = datetime.now(UTC)
        if "$set" not in update:
            update["$set"] = {}
        update["$set"]["updated_at"] = now

        if upsert:
            if "$setOnInsert" not in update:
                update["$setOnInsert"] = {}
            update["$setOnInsert"]["created_at"] = now

        return update

    async def _update_one(
        self,
        coll: AsyncCollection,
        filter: Dict,
        update: Dict,
        upsert: bool = False,
        array_filters: list[Dict] | None = None,
    ):
        """Wrapper for update_one that adds updated_at to every update.
        For upsert operations, it also adds created_at (only if a new document is created)
        using MongoDB's $setOnInsert operator.
        """
        update = self._add_modify_update_fields(update, upsert)
        return await coll.update_one(
            filter, update, upsert=upsert, array_filters=array_filters
        )

    async def _insert_many(self, coll: AsyncCollection, documents: list):
        """Insert multiple documents into the collection."""
        _documents = []
        for document in documents:
            document = self._add_default_insert_fields(document)
            _documents.append(document)
        return await coll.insert_many(_documents)

    async def _update_many(
        self, coll: AsyncCollection, filter: Dict, update: Dict, upsert: bool = False
    ):
        """Wrapper for update_many that adds updated_at to every update.
        For upsert operations, it also adds created_at (only if a new document is created)
        using MongoDB's $setOnInsert operator.
        """
        update = self._add_modify_update_fields(update, upsert)
        return await coll.update_many(filter, update, upsert=upsert)