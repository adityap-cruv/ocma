import json
import logging
import sqlite3
from pathlib import Path
from typing import Any

from pymongo import MongoClient

from config import DB_NAME, MONGO_URL

logger = logging.getLogger(__name__)


def _flatten_dict(data: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    flat: dict[str, Any] = {}
    for key, value in data.items():
        full_key = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            flat.update(_flatten_dict(value, full_key))
        else:
            flat[full_key] = value
    return flat


def _sqlite_serialize(value: Any) -> Any:
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return value


def build_ai_models_sqlite_cache(
    db_path: Path = Path("@_cache/ai_models.db"),
    mongo_collection: str = "ai-models-filtered",
    sqlite_table: str = "ai_models_filtered",
) -> None:
    """
    Read documents from Mongo and write a flattened SQLite cache table.
    """
    db_path.parent.mkdir(parents=True, exist_ok=True)

    client = MongoClient(MONGO_URL)
    try:
        documents = list(client[DB_NAME][mongo_collection].find({}))
    finally:
        client.close()

    for doc in documents:
        doc.pop("_id", None)

    logger.info(
        "sqlite cache source db=%s collection=%s docs=%s",
        DB_NAME,
        mongo_collection,
        len(documents),
    )

    conn = sqlite3.connect(db_path)
    try:
        conn.execute(f'DROP TABLE IF EXISTS "{sqlite_table}"')

        if not documents:
            conn.execute(
                f'CREATE TABLE IF NOT EXISTS "{sqlite_table}" ("_empty" INTEGER)'
            )
            conn.commit()
            logger.info("sqlite cache created empty table=%s path=%s", sqlite_table, db_path)
            return

        rows = [_flatten_dict(doc) for doc in documents]
        all_columns = sorted({column for row in rows for column in row.keys()})

        col_defs = ", ".join(f'"{column}" TEXT' for column in all_columns)
        conn.execute(f'CREATE TABLE "{sqlite_table}" ({col_defs})')

        placeholders = ", ".join("?" for _ in all_columns)
        column_names = ", ".join(f'"{column}"' for column in all_columns)
        insert_sql = (
            f'INSERT INTO "{sqlite_table}" ({column_names}) VALUES ({placeholders})'
        )

        insert_rows = []
        for row in rows:
            insert_rows.append(
                [_sqlite_serialize(row.get(column)) for column in all_columns]
            )

        conn.executemany(insert_sql, insert_rows)
        conn.commit()
        logger.info(
            "sqlite cache write complete table=%s rows=%s path=%s",
            sqlite_table,
            len(insert_rows),
            db_path,
        )
    finally:
        conn.close()
