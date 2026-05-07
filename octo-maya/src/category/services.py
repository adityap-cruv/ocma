import logging
from collections import defaultdict

import sentry_sdk
from fastapi import APIRouter, HTTPException, Query

from app.routes.category.models import (
    CategoryListItem,
    CategoryListResponse,
    SubcategoryListItem,
)
from app.database import db
from src.category.enums import CapabilityCategoryType

router = APIRouter(prefix="/categories", tags=["Categories"])
logger = logging.getLogger(__name__)


@router.get("", response_model=CategoryListResponse)
async def list_categories(
    category_type: CapabilityCategoryType | None = Query(
        default=None,
        alias="type",
        description="Filter by category type",
    ),
):
    if (
        getattr(db, "db", None) is None
        or not hasattr(db, "capability_category")
        or not hasattr(db, "capability_subcategory")
    ):
        raise HTTPException(
            500, "MongoDB capability_category collection is not initialized"
        )

    query: dict = {}
    if category_type is not None:
        query["type"] = category_type

    try:
        category_docs = await db.capability_category.find(query).sort("title", 1).to_list(
            10000
        )
        subcategory_docs = await db.capability_subcategory.find({}).sort("title", 1).to_list(
            10000
        )
    except Exception as exc:
        logger.exception("Failed to fetch capability categories")
        sentry_sdk.capture_exception(exc)
        raise HTTPException(500, "Failed to fetch capability categories") from exc

    subcategories_by_category_id: dict[str, list[SubcategoryListItem]] = defaultdict(list)
    for doc in subcategory_docs:
        category_id = str(doc.get("category_id") or "")
        if not category_id:
            continue
        subcategories_by_category_id[category_id].append(
            SubcategoryListItem(
                id=str(doc.get("_id")),
                category_id=category_id,
                title=str(doc.get("title", "")),
            )
        )

    categories = [
        CategoryListItem(
            id=str(doc.get("_id")),
            title=str(doc.get("title", "")),
            type=doc.get("type", CapabilityCategoryType.TASK),
            subcategories=subcategories_by_category_id.get(str(doc.get("_id")), []),
        )
        for doc in category_docs
    ]
    return CategoryListResponse(count=len(categories), categories=categories)
