from typing import Optional, List

from app.database.models import Field, MetaBaseModel, BaseModel


class OctoHead(MetaBaseModel):
    """OctoHead record that can reference one or more capabilities."""

    id: Optional[str] = Field(default=None, description="OctoHead document ID")
    title: str = Field(min_length=1, description="Generated headline/title text")
    capability_ids: list[str] = Field(
        default_factory=list,
        description="Foreign keys to ai-capability._id",
    )
    system_prompt: Optional[str] = Field(
        default=None,
        description="Optional system prompt used to generate this octo head",
    )


class CreateOctoHeadRequest(BaseModel):
    """Payload for creating an OctoHead record."""

    brand_id: str = Field(min_length=1, description="Brand associated with this octo head")
    created_by: str = Field(min_length=1, description="Actor creating this octo head")
    title: str = Field(min_length=1, description="Generated headline/title text")
    capability_ids: list[str] = Field(
        min_length=1,
        description="Foreign keys to ai-capability._id",
    )
    system_prompt: Optional[str] = Field(
        default=None,
        description="Optional system prompt used to generate this octo head",
    )


class OctoHeadResponse(BaseModel):
    status: str = Field(default="success")
    octo_head: OctoHead = Field(description="Created octo head document")


class OctoHeadListResponse(BaseModel):
    status: str = Field(default="success")
    count: int = Field(ge=0, description="Total records returned")
    octo_heads: List[OctoHead] = Field(default_factory=list)
