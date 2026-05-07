import logging
from typing import Optional
from urllib.parse import urlparse

import sentry_sdk
import httpx
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pymongo import ASCENDING, DESCENDING
from bson import ObjectId

from app.database import db
from src.repositories.llms.models import AIModel as AIModelDocument
from src.repositories.llms.services import stream_models_sql_agent_sse
from .models import (
    ListModelsResponse,
    ModelDetailResponse,
    ModelsSummaryResponse,
    TopPerformersResponse,
    ModelSortBy,
    SortOrder,
    ModalityFilter,
    ModelsSQLAgentStreamRequest,
)

router = APIRouter(prefix="/models", tags=["AI Models"])
logger = logging.getLogger(__name__)


def _validate_proxy_url(url: str) -> str:
    normalized = str(url or "").strip()
    if not normalized:
        raise HTTPException(422, "url query param is required")

    parsed = urlparse(normalized)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise HTTPException(400, "Only absolute http/https URLs are allowed")

    if not parsed.path:
        raise HTTPException(400, "Proxy URL must include a path")

    return normalized


def build_filter_query(
    search: Optional[str],
    modality: Optional[ModalityFilter],
    min_context_length: Optional[int],
    max_context_length: Optional[int],
    min_intelligence_percentile: Optional[int],
    max_intelligence_percentile: Optional[int],
    min_coding_percentile: Optional[int],
    max_coding_percentile: Optional[int],
    min_agentic_percentile: Optional[int],
    max_agentic_percentile: Optional[int],
    provider_name: Optional[str],
    min_activity_count: Optional[int],
    max_activity_count: Optional[int],
    min_prompt_price: Optional[float],
    max_prompt_price: Optional[float],
    min_completion_price: Optional[float],
    max_completion_price: Optional[float],
    has_benchmarks: Optional[bool],
    has_activity: Optional[bool],
) -> dict:
    """
    Build MongoDB filter query from query parameters.
    """
    query = {}

    # Text search in name and description
    if search:
        query["$or"] = [
            {"base.name": {"$regex": search, "$options": "i"}},
            {"base.description": {"$regex": search, "$options": "i"}},
            {"base.canonical_slug": {"$regex": search, "$options": "i"}},
        ]

    # Modality filter
    if modality:
        query["base.architecture.modality"] = modality.value

    # Context length range
    if min_context_length is not None:
        query["base.context_length"] = query.get("base.context_length", {})
        query["base.context_length"]["$gte"] = min_context_length
    if max_context_length is not None:
        query["base.context_length"] = query.get("base.context_length", {})
        query["base.context_length"]["$lte"] = max_context_length

    # Intelligence percentile range
    if min_intelligence_percentile is not None:
        query["benchmark.data.0.percentiles.intelligence_percentile"] = query.get(
            "benchmark.data.0.percentiles.intelligence_percentile", {}
        )
        query["benchmark.data.0.percentiles.intelligence_percentile"][
            "$gte"
        ] = min_intelligence_percentile
    if max_intelligence_percentile is not None:
        query["benchmark.data.0.percentiles.intelligence_percentile"] = query.get(
            "benchmark.data.0.percentiles.intelligence_percentile", {}
        )
        query["benchmark.data.0.percentiles.intelligence_percentile"][
            "$lte"
        ] = max_intelligence_percentile

    # Coding percentile range
    if min_coding_percentile is not None:
        query["benchmark.data.0.percentiles.coding_percentile"] = query.get(
            "benchmark.data.0.percentiles.coding_percentile", {}
        )
        query["benchmark.data.0.percentiles.coding_percentile"][
            "$gte"
        ] = min_coding_percentile
    if max_coding_percentile is not None:
        query["benchmark.data.0.percentiles.coding_percentile"] = query.get(
            "benchmark.data.0.percentiles.coding_percentile", {}
        )
        query["benchmark.data.0.percentiles.coding_percentile"][
            "$lte"
        ] = max_coding_percentile

    # Agentic percentile range
    if min_agentic_percentile is not None:
        query["benchmark.data.0.percentiles.agentic_percentile"] = query.get(
            "benchmark.data.0.percentiles.agentic_percentile", {}
        )
        query["benchmark.data.0.percentiles.agentic_percentile"][
            "$gte"
        ] = min_agentic_percentile
    if max_agentic_percentile is not None:
        query["benchmark.data.0.percentiles.agentic_percentile"] = query.get(
            "benchmark.data.0.percentiles.agentic_percentile", {}
        )
        query["benchmark.data.0.percentiles.agentic_percentile"][
            "$lte"
        ] = max_agentic_percentile

    # Provider filter
    if provider_name:
        query["providers.data.name"] = {"$regex": provider_name, "$options": "i"}

    # Activity count range
    if min_activity_count is not None:
        query["activity.data.top_apps_chart.0.count"] = query.get(
            "activity.data.top_apps_chart.0.count", {}
        )
        query["activity.data.top_apps_chart.0.count"]["$gte"] = min_activity_count
    if max_activity_count is not None:
        query["activity.data.top_apps_chart.0.count"] = query.get(
            "activity.data.top_apps_chart.0.count", {}
        )
        query["activity.data.top_apps_chart.0.count"]["$lte"] = max_activity_count

    # Pricing filters
    if min_prompt_price is not None:
        # Convert price string to float for comparison
        query["base.pricing.prompt"] = query.get("base.pricing.prompt", {})
        query["base.pricing.prompt"]["$gte"] = str(min_prompt_price)
    if max_prompt_price is not None:
        query["base.pricing.prompt"] = query.get("base.pricing.prompt", {})
        query["base.pricing.prompt"]["$lte"] = str(max_prompt_price)

    if min_completion_price is not None:
        query["base.pricing.completion"] = query.get("base.pricing.completion", {})
        query["base.pricing.completion"]["$gte"] = str(min_completion_price)
    if max_completion_price is not None:
        query["base.pricing.completion"] = query.get("base.pricing.completion", {})
        query["base.pricing.completion"]["$lte"] = str(max_completion_price)

    # Existence filters
    if has_benchmarks is not None:
        if has_benchmarks:
            query["benchmark.data"] = {"$exists": True, "$ne": []}
        else:
            query["$or"] = [
                {"benchmark.data": {"$exists": False}},
                {"benchmark.data": []},
            ]

    if has_activity is not None:
        if has_activity:
            query["activity.data"] = {"$exists": True, "$ne": None}
        else:
            query["$or"] = [
                {"activity.data": {"$exists": False}},
                {"activity.data": None},
            ]

    return query


@router.get("/proxy")
async def proxy_openrouter_asset(url: str = Query(..., description="Absolute http/https asset URL to proxy")):
    target_url = _validate_proxy_url(url)
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=20.0) as client:
            response = await client.get(target_url)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to proxy OpenRouter asset")
        sentry_sdk.capture_exception(exc)
        raise HTTPException(502, "Failed to fetch proxied asset") from exc

    content_type = response.headers.get("content-type", "application/octet-stream")
    cache_control = response.headers.get("cache-control", "public, max-age=3600")
    etag = response.headers.get("etag")

    if response.status_code >= 400:
        raise HTTPException(response.status_code, "Failed to fetch proxied asset")

    headers = {
        "Cache-Control": cache_control,
    }
    if etag:
        headers["ETag"] = etag

    return Response(
        content=response.content,
        media_type=content_type,
        headers=headers,
    )


def get_sort_field(sort_by: ModelSortBy) -> str:
    """
    Map sort_by enum to MongoDB field path.
    """
    sort_field_mapping = {
        ModelSortBy.INTELLIGENCE_PERCENTILE: "benchmark.data.0.percentiles.intelligence_percentile",
        ModelSortBy.CODING_PERCENTILE: "benchmark.data.0.percentiles.coding_percentile",
        ModelSortBy.AGENTIC_PERCENTILE: "benchmark.data.0.percentiles.agentic_percentile",
        ModelSortBy.ACTIVITY_COUNT: "activity.data.top_apps_chart.0.count",
        ModelSortBy.CREATED_DATE: "base.created",
        ModelSortBy.CONTEXT_LENGTH: "base.context_length",
        ModelSortBy.PROMPT_PRICE: "base.pricing.prompt",
        ModelSortBy.COMPLETION_PRICE: "base.pricing.completion",
    }
    return sort_field_mapping.get(sort_by, "base.created")


@router.get("", response_model=ListModelsResponse)
async def list_models(
    limit: int = Query(50, ge=1, le=100, description="Number of models to return"),
    offset: int = Query(0, ge=0, description="Number of models to skip"),
    sort_by: ModelSortBy = Query(
        ModelSortBy.INTELLIGENCE_PERCENTILE, description="Field to sort by"
    ),
    sort_order: SortOrder = Query(SortOrder.DESC, description="Sort order (asc/desc)"),
    search: Optional[str] = Query(
        None, description="Search in name, description, or slug"
    ),
    modality: Optional[ModalityFilter] = Query(
        None, description="Filter by modality type"
    ),
    min_context_length: Optional[int] = Query(
        None, ge=0, description="Minimum context length"
    ),
    max_context_length: Optional[int] = Query(
        None, ge=0, description="Maximum context length"
    ),
    min_intelligence_percentile: Optional[int] = Query(
        None, ge=0, le=100, description="Minimum intelligence percentile"
    ),
    max_intelligence_percentile: Optional[int] = Query(
        None, ge=0, le=100, description="Maximum intelligence percentile"
    ),
    min_coding_percentile: Optional[int] = Query(
        None, ge=0, le=100, description="Minimum coding percentile"
    ),
    max_coding_percentile: Optional[int] = Query(
        None, ge=0, le=100, description="Maximum coding percentile"
    ),
    min_agentic_percentile: Optional[int] = Query(
        None, ge=0, le=100, description="Minimum agentic percentile"
    ),
    max_agentic_percentile: Optional[int] = Query(
        None, ge=0, le=100, description="Maximum agentic percentile"
    ),
    provider_name: Optional[str] = Query(
        None, description="Filter by provider name (partial match)"
    ),
    min_activity_count: Optional[int] = Query(
        None, ge=0, description="Minimum activity count"
    ),
    max_activity_count: Optional[int] = Query(
        None, ge=0, description="Maximum activity count"
    ),
    min_prompt_price: Optional[float] = Query(
        None, ge=0, description="Minimum prompt price"
    ),
    max_prompt_price: Optional[float] = Query(
        None, ge=0, description="Maximum prompt price"
    ),
    min_completion_price: Optional[float] = Query(
        None, ge=0, description="Minimum completion price"
    ),
    max_completion_price: Optional[float] = Query(
        None, ge=0, description="Maximum completion price"
    ),
    has_benchmarks: Optional[bool] = Query(
        None, description="Filter models with/without benchmark data"
    ),
    has_activity: Optional[bool] = Query(
        None, description="Filter models with/without activity data"
    ),
):
    """
    List AI models with comprehensive filtering and sorting options.

    **Sorting Options:**
    - intelligence_percentile: Sort by AI intelligence benchmark
    - coding_percentile: Sort by coding ability benchmark
    - agentic_percentile: Sort by agentic capability benchmark
    - activity_count: Sort by usage/popularity
    - created: Sort by model creation date
    - context_length: Sort by context window size
    - prompt_price: Sort by prompt token price
    - completion_price: Sort by completion token price

    **Filtering Options:**
    - Search by name, description, or slug
    - Filter by modality (text, multimodal, image, audio)
    - Filter by context length range
    - Filter by benchmark percentiles (intelligence, coding, agentic)
    - Filter by provider name
    - Filter by activity/usage count
    - Filter by pricing (prompt and completion prices)
    - Filter by data availability (benchmarks, activity)
    """
    try:
        logger.info(
            "list_models called with limit=%s offset=%s sort_by=%s sort_order=%s",
            limit,
            offset,
            sort_by.value,
            sort_order.value,
        )
        # Build filter query
        query = build_filter_query(
            search=search,
            modality=modality,
            min_context_length=min_context_length,
            max_context_length=max_context_length,
            min_intelligence_percentile=min_intelligence_percentile,
            max_intelligence_percentile=max_intelligence_percentile,
            min_coding_percentile=min_coding_percentile,
            max_coding_percentile=max_coding_percentile,
            min_agentic_percentile=min_agentic_percentile,
            max_agentic_percentile=max_agentic_percentile,
            provider_name=provider_name,
            min_activity_count=min_activity_count,
            max_activity_count=max_activity_count,
            min_prompt_price=min_prompt_price,
            max_prompt_price=max_prompt_price,
            min_completion_price=min_completion_price,
            max_completion_price=max_completion_price,
            has_benchmarks=has_benchmarks,
            has_activity=has_activity,
        )
        logger.info("list_models query=%s", query)

        # Debug signals to verify DB/collection contents independently of filters.
        raw_count = await db.llm_models.estimated_document_count()
        logger.info("llm_models estimated_document_count=%s", raw_count)

        # Get total count
        total_count = await db.llm_models.count_documents(query)
        logger.info("list_models matched_count=%s", total_count)

        # Get sort direction
        sort_direction = DESCENDING if sort_order == SortOrder.DESC else ASCENDING

        # Get sort field
        sort_field = get_sort_field(sort_by)

        # Query with pagination and sorting
        cursor = (
            db.llm_models.find(query)
            .sort(sort_field, sort_direction)
            .skip(offset)
            .limit(limit)
        )

        models = await cursor.to_list(length=limit)
        logger.info("list_models returned_count=%s", len(models))
        if not models:
            sample_doc = await db.llm_models.find_one({})
            logger.info(
                "list_models sample_doc_exists=%s sample_doc_keys=%s",
                bool(sample_doc),
                list(sample_doc.keys())[:10] if sample_doc else [],
            )

        # Convert ObjectId to string for JSON serialization
        for i, model in enumerate(models):
            if "_id" in model:
                model["_id"] = str(model["_id"])
            # Normalize payload using canonical Pydantic schema
            # (e.g., provider icon relative URLs -> absolute URLs).
            models[i] = AIModelDocument.model_validate(model).model_dump(mode="json")

        return ListModelsResponse(
            status="success",
            count=total_count,
            returned_count=len(models),
            models=models,
        )

    except Exception as e:
        sentry_sdk.capture_exception(e)
        raise HTTPException(500, f"Failed to fetch models: {str(e)}")


@router.post("/ask/stream")
async def stream_models_sql_agent(request: ModelsSQLAgentStreamRequest):
    return stream_models_sql_agent_sse(
        question=request.question,
        model=request.model,
        history=[msg.model_dump() for msg in request.history],
    )


@router.get("/{model_id}", response_model=ModelDetailResponse)
async def get_model(model_id: str):
    """
    Get detailed information about a specific AI model by ID.

    Returns complete model data including:
    - Base model information (name, description, pricing, context length)
    - Benchmark scores and percentiles
    - Available endpoints and providers
    - Activity/usage statistics
    - Provider information
    """
    try:
        # Try to find by the 'id' field first (canonical model ID)
        model = await db.llm_models.find_one({"id": model_id})

        # If not found, try by MongoDB _id
        if not model:
            try:
                model = await db.llm_models.find_one({"_id": ObjectId(model_id)})
            except Exception:
                pass

        if not model:
            raise HTTPException(404, f"Model with ID '{model_id}' not found")

        # Convert ObjectId to string
        if "_id" in model:
            model["_id"] = str(model["_id"])

        return ModelDetailResponse(status="success", model=model)

    except HTTPException:
        raise
    except Exception as e:
        sentry_sdk.capture_exception(e)
        raise HTTPException(500, f"Failed to fetch model: {str(e)}")


@router.get("/stats/summary", response_model=ModelsSummaryResponse)
async def get_models_summary():
    """
    Get summary statistics about AI models in the database.

    Returns:
    - Total model count
    - Count by modality
    - Average context length
    - Percentile distributions
    - Price ranges
    """
    try:
        pipeline = [
            {
                "$group": {
                    "_id": None,
                    "total_models": {"$sum": 1},
                    "avg_context_length": {"$avg": "$base.context_length"},
                    "min_context_length": {"$min": "$base.context_length"},
                    "max_context_length": {"$max": "$base.context_length"},
                    "avg_intelligence_percentile": {
                        "$avg": "$benchmark.data.0.percentiles.intelligence_percentile"
                    },
                    "avg_coding_percentile": {
                        "$avg": "$benchmark.data.0.percentiles.coding_percentile"
                    },
                    "avg_agentic_percentile": {
                        "$avg": "$benchmark.data.0.percentiles.agentic_percentile"
                    },
                }
            }
        ]

        cursor = db.llm_models.aggregate(pipeline)
        stats = await cursor.to_list(length=1)

        # Get modality breakdown
        modality_pipeline = [
            {"$group": {"_id": "$base.architecture.modality", "count": {"$sum": 1}}},
            {"$sort": {"count": -1}},
        ]
        modality_cursor = db.llm_models.aggregate(modality_pipeline)
        modality_breakdown = await modality_cursor.to_list(length=None)

        return ModelsSummaryResponse(
            status="success",
            summary=stats[0] if stats else {},
            modality_breakdown=modality_breakdown,
        )

    except Exception as e:
        sentry_sdk.capture_exception(e)
        raise HTTPException(500, f"Failed to fetch summary: {str(e)}")


@router.get("/stats/top-performers", response_model=TopPerformersResponse)
async def get_top_performers(
    limit: int = Query(10, ge=1, le=50, description="Number of top models to return"),
    metric: ModelSortBy = Query(
        ModelSortBy.INTELLIGENCE_PERCENTILE, description="Metric to rank by"
    ),
):
    """
    Get top performing models based on a specific metric.

    Metrics available:
    - intelligence_percentile
    - coding_percentile
    - agentic_percentile
    - activity_count
    - context_length
    """
    try:
        sort_field = get_sort_field(metric)

        cursor = (
            db.llm_models.find({sort_field: {"$exists": True}})
            .sort(sort_field, DESCENDING)
            .limit(limit)
        )

        models = await cursor.to_list(length=limit)

        # Convert ObjectId to string
        for model in models:
            if "_id" in model:
                model["_id"] = str(model["_id"])

        return TopPerformersResponse(
            status="success",
            metric=metric.value,
            count=len(models),
            top_models=models,
        )

    except Exception as e:
        sentry_sdk.capture_exception(e)
        raise HTTPException(500, f"Failed to fetch top performers: {str(e)}")
