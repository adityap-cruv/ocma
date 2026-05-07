from typing import Any, Optional, List
from pydantic import BaseModel, Field, RootModel, model_serializer
from enum import Enum


class SortOrder(str, Enum):
    """Sort order for query results"""
    ASC = "asc"
    DESC = "desc"


class ModelSortBy(str, Enum):
    """Fields available for sorting AI models"""
    INTELLIGENCE_PERCENTILE = "intelligence_percentile"
    CODING_PERCENTILE = "coding_percentile"
    AGENTIC_PERCENTILE = "agentic_percentile"
    ACTIVITY_COUNT = "activity_count"
    CREATED_DATE = "created"
    CONTEXT_LENGTH = "context_length"
    PROMPT_PRICE = "prompt_price"
    COMPLETION_PRICE = "completion_price"


class ModalityFilter(str, Enum):
    """Model modality types for filtering"""
    TEXT = "text"
    MULTIMODAL = "multimodal"
    IMAGE = "image"
    AUDIO = "audio"


class ListModelSerializer(RootModel[dict[str, Any]]):
    """Serializer for list responses that omits heavy fields."""

    @model_serializer(mode="plain")
    def serialize_model(self) -> dict[str, Any]:
        data = dict(self.root)
        data.pop("endpoints", None)
        return data


class ListModelsResponse(BaseModel):
    """Response model for listing AI models"""
    status: str = Field(default="success")
    count: int = Field(description="Total number of models matching filters")
    returned_count: int = Field(description="Number of models returned in this response")
    models: List[ListModelSerializer] = Field(
        description="List of AI models without endpoints payload"
    )


class ModelDetailResponse(BaseModel):
    """Response model for single model details"""
    status: str = Field(default="success")
    model: dict = Field(description="AI model details")


class ModelsSummaryResponse(BaseModel):
    """Response model for models summary statistics"""
    status: str = Field(default="success")
    summary: dict = Field(description="Aggregate statistics")
    modality_breakdown: List[dict] = Field(description="Count by modality")


class TopPerformersResponse(BaseModel):
    """Response model for top performing models"""
    status: str = Field(default="success")
    metric: str = Field(description="Metric used for ranking")
    count: int = Field(description="Number of models returned")
    top_models: List[dict] = Field(description="Top performing models")


class ErrorResponse(BaseModel):
    """Standard error response"""
    status: str = Field(default="error")
    message: str = Field(description="Error message")
    detail: Optional[str] = Field(default=None, description="Additional error details")


class ChatMessage(BaseModel):
    """Message item for chat history."""
    role: str = Field(description="Message role: user/assistant/system")
    content: str = Field(description="Message text content")


class ModelsSQLAgentStreamRequest(BaseModel):
    """Request payload for SQL agent SSE stream."""
    question: str = Field(min_length=1, description="User question for the SQL agent")
    model: str = Field(
        default="openai/gpt-oss-120b",
        description="OpenRouter model identifier",
    )
    history: List[ChatMessage] = Field(
        default_factory=list,
        description="Optional prior chat turns",
    )
