import logging
from datetime import datetime, timezone

import sentry_sdk
from bson import ObjectId
from fastapi import APIRouter, HTTPException

from app.database import db
from .models import (
    CreateOctoHeadRequest,
    OctoHead,
    OctoHeadListResponse,
    OctoHeadResponse,
)

router = APIRouter(prefix="/octo-head", tags=["Octo Head"])
logger = logging.getLogger(__name__)


def _parse_object_ids(values: list[str], field_name: str) -> list[ObjectId]:
    parsed: list[ObjectId] = []
    invalid: list[str] = []
    for value in values:
        raw = value.strip()
        if ObjectId.is_valid(raw):
            parsed.append(ObjectId(raw))
        else:
            invalid.append(value)
    if invalid:
        raise HTTPException(
            422,
            f"Invalid ObjectId(s) in {field_name}: {', '.join(invalid)}",
        )
    return parsed


@router.post("", response_model=OctoHeadResponse)
async def create_octo_head(request: CreateOctoHeadRequest):
    if getattr(db, "db", None) is None or not hasattr(db, "octo_head"):
        raise HTTPException(500, "MongoDB octo_head collection is not initialized")
    if not hasattr(db, "capability"):
        raise HTTPException(500, "MongoDB capability collection is not initialized")

    capability_object_ids = _parse_object_ids(request.capability_ids, "capability_ids")
    matched_count = await db.capability.count_documents(
        {"_id": {"$in": capability_object_ids}}
    )
    if matched_count != len(set(capability_object_ids)):
        raise HTTPException(400, "One or more capability_ids do not exist")

    document = {
        "brand_id": request.brand_id.strip(),
        "created_by": request.created_by.strip(),
        "title": request.title.strip(),
        "capability_ids": [str(oid) for oid in capability_object_ids],
        "system_prompt": request.system_prompt,
        "created_at": datetime.now(timezone.utc),
        "updated_at": datetime.now(timezone.utc),
    }

    try:
        result = await db._insert_one(db.octo_head, document)
    except Exception as exc:
        logger.exception("Failed to create octo head")
        sentry_sdk.capture_exception(exc)
        raise HTTPException(500, "Failed to create octo head") from exc

    created = await db.octo_head.find_one({"_id": result.inserted_id})
    if not created:
        raise HTTPException(500, "Failed to read created octo head")

    octo_head = OctoHead(
        id=str(created["_id"]),
        brand_id=created.get("brand_id", ""),
        created_by=created.get("created_by", ""),
        created_at=created.get("created_at"),
        updated_at=created.get("updated_at"),
        title=created.get("title", ""),
        capability_ids=created.get("capability_ids", []),
        system_prompt=created.get("system_prompt"),
    )
    return OctoHeadResponse(status="success", octo_head=octo_head)


@router.get("", response_model=OctoHeadListResponse)
async def list_octo_heads():
    if getattr(db, "db", None) is None or not hasattr(db, "octo_head"):
        raise HTTPException(500, "MongoDB octo_head collection is not initialized")

    try:
        docs = await db.octo_head.find({}).sort("created_at", -1).to_list(length=10000)
    except Exception as exc:
        logger.exception("Failed to list octo heads")
        sentry_sdk.capture_exception(exc)
        raise HTTPException(500, "Failed to fetch octo heads") from exc

    octo_heads = [
        OctoHead(
            id=str(doc.get("_id")),
            brand_id=doc.get("brand_id", ""),
            created_by=doc.get("created_by", ""),
            created_at=doc.get("created_at"),
            updated_at=doc.get("updated_at"),
            title=doc.get("title", ""),
            capability_ids=doc.get("capability_ids", []),
            system_prompt=doc.get("system_prompt"),
        )
        for doc in docs
    ]

    return OctoHeadListResponse(
        status="success",
        count=len(octo_heads),
        octo_heads=octo_heads,
    )
