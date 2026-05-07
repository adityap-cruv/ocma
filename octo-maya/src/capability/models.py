import re

from pydantic import ConfigDict, field_validator

from app.database.models import Field, MetaBaseModel, BaseModel
from src.agent.models import BaseAgent
from src.category.enums import CapabilityCategoryType

_MAX_TAG_WORDS = 3


def _normalize_short_tag(value: str, field_name: str) -> str:
    normalized = re.sub(r"\s+", " ", value).strip()
    if not normalized:
        raise ValueError(f"{field_name} cannot be empty")
    if len(normalized.split(" ")) > _MAX_TAG_WORDS:
        raise ValueError(f"{field_name} must be at most {_MAX_TAG_WORDS} words")
    return normalized


class PreviewAsset(BaseModel):
    """A single ordered media asset used to preview a capability."""

    media_url: str = Field(description="URL pointing to the media file.")
    mime_type: str = Field(
        description="MIME type of the media file (e.g. 'image/png')."
    )
    order: int = Field(
        description="Display position relative to other preview assets. Lower values appear first."
    )


class CapabilityAgentGenerationResponse(BaseAgent):
    """
    Response model to be used by an LLM to generate a new Agent based on a user's
    request inside the context of a new Capability.
    """

    model_config = ConfigDict(extra="forbid")


class CapabilityGenerationResponse(BaseModel):
    """
    Response model to be used by an LLM to generate a new Capability based on a
    user's request.
    """

    model_config = ConfigDict(extra="forbid")

    title: str = Field(
        description="A concise title for the new capability, summarizing its main function, purpose, or benefit to non-technical users."
    )
    description: str = Field(
        description="A detailed description of the new capability, explaining what it does, how it works, and the value it provides to users."
    )
    task: str = Field(
        description="A short, human-readable task label in Title Case describing what the capability does, ideally 1 word and at most 3 words."
    )
    sub_task: str = Field(
        description="A short, human-readable sub-task label in Title Case that is more specific than task, ideally 1 word and at most 3 words."
    )
    goal: str = Field(
        description="A short, human-readable primary goal label in Title Case describing the user outcome, ideally 1 word and at most 3 words."
    )
    sub_goal: str = Field(
        description="A short, human-readable sub-goal label in Title Case that is more specific than goal, ideally 1 word and at most 3 words."
    )
    agent_orchestration_prompt: str = Field(
        description="A prompt that defines how multiple agents associated with this capability should interact and work together."
    )
    agents: list[CapabilityAgentGenerationResponse] = Field(
        description="A list of agents that should be created and associated with this capability."
    )

    @field_validator("title", "description", "agent_orchestration_prompt")
    @classmethod
    def validate_non_empty_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("field cannot be empty")
        return normalized

    @field_validator("task", "sub_task", "goal", "sub_goal")
    @classmethod
    def validate_short_tags(cls, value: str, info) -> str:
        return _normalize_short_tag(value, info.field_name)

    @field_validator("agents")
    @classmethod
    def validate_agents(cls, value: list[CapabilityAgentGenerationResponse]):
        if not value:
            raise ValueError("agents must contain at least one agent")
        return value


class Capability(MetaBaseModel):
    """
    A discrete skill or function an agent can perform.
    Capabilities are categorized, previewed with media, and associated with
    agents, users, and communities that contribute to or use them.
    """

    title: str = Field(description="Short display name for the capability.")
    description: str = Field(
        description="Full explanation of what the capability does."
    )
    task_category_id: str = Field(
        description="Foreign key referencing the capability's task CapabilityCategory."
    )
    task_subcategory_id: str = Field(
        description="Foreign key referencing the capability's task CapabilitySubcategory."
    )
    goal_category_id: str = Field(
        description="Foreign key referencing the capability's goal CapabilityCategory."
    )
    goal_subcategory_id: str = Field(
        description="Foreign key referencing the capability's goal CapabilitySubcategory."
    )
    agent_orchestration_prompt: str = Field(
        description="Prompt describing how the associated agents should work together."
    )
    is_published: bool = Field(
        default=False,
        description="Whether the capability is currently published.",
    )
    is_cloned: bool = Field(
        default=False,
        description="Whether the capability was cloned from another capability.",
    )
    likes: int = Field(
        default=0,
        ge=0,
        description="Number of likes for this capability.",
    )
    protected_last_months: int = Field(
        default=0,
        ge=0,
        description="Aggregate protected metric over recent months.",
    )
    protected_last_months_trend: list[int] = Field(
        default_factory=list,
        description="Trend data points for the protected metric chart.",
    )
    domains: int = Field(
        default=0,
        ge=0,
        description="Estimated domains/reach count used by the capability card.",
    )
    followings: int = Field(
        default=0,
        ge=0,
        description="Estimated follower count used by the capability card.",
    )
    agent_names: list[str] = Field(
        default_factory=list,
        description="Cached display names of associated agents for list responses.",
    )
    collab_community_names: list[str] = Field(
        default_factory=list,
        description="Cached display names of collaborating communities.",
    )
    knowledge_contributor_names: list[str] = Field(
        default_factory=list,
        description="Cached display names of knowledge contributors.",
    )
    preview_assets: list[PreviewAsset] = Field(
        default_factory=list,
        description="Ordered list of media assets shown as a preview of this capability.",
    )
    agent_ids: list[str] = Field(
        default_factory=list,
        description="IDs of agents that implement or are associated with this capability.",
    )
    contributing_user_ids: list[str] = Field(
        default_factory=list,
        description="IDs of users who have contributed assets or data toward this capability.",
    )
    contributing_community_ids: list[str] = Field(
        default_factory=list,
        description="IDs of communities whose members have contributed to this capability.",
    )


class CapabilityListItem(BaseModel):
    """Summary payload for capability list and filter responses."""

    id: str = Field(description="Capability ID")
    title: str = Field(description="Capability title")
    description: str = Field(description="Capability description")
    owner: str = Field(description="Capability owner or brand id")
    is_published: bool = Field(
        default=False,
        description="Whether the capability is currently published.",
    )
    is_cloned: bool = Field(
        default=False,
        description="Whether this capability was cloned from another source.",
    )
    likes: int = Field(
        default=0,
        ge=0,
        description="Total number of likes for this capability.",
    )
    protected_last_months: int = Field(
        default=0,
        ge=0,
        description="Aggregate protected value over the last months.",
    )
    protected_last_months_trend: list[int] = Field(
        default_factory=list,
        description="Trend points used to render last-months chart.",
    )
    domains: int = Field(
        default=0,
        ge=0,
        description="Estimated domains/reach count shown on the card.",
    )
    followings: int = Field(
        default=0,
        ge=0,
        description="Estimated follower count shown on the card.",
    )
    agent_names: list[str] = Field(
        default_factory=list,
        description="Resolved display names for associated agents.",
    )
    collab_community_names: list[str] = Field(
        default_factory=list,
        description="Resolved display names for collaborating communities.",
    )
    knowledge_contributor_names: list[str] = Field(
        default_factory=list,
        description="Resolved display names for knowledge contributors.",
    )
    task_category_id: str = Field(description="Task category ID")
    task_subcategory_id: str = Field(description="Task subcategory ID")
    goal_category_id: str = Field(description="Goal category ID")
    goal_subcategory_id: str = Field(description="Goal subcategory ID")
    agents: int = Field(ge=0, description="Count of associated agents")
    collab_communities: int = Field(
        ge=0,
        description="Count of contributing communities",
    )
    knowledge_contributors: int = Field(
        ge=0,
        description="Count of contributing users",
    )
    is_added: bool = Field(
        default=False,
        description="Whether this capability is already linked to the requested octo head.",
    )


class CapabilityListResponse(BaseModel):
    """API response for listing or filtering capabilities."""

    status: str = Field(default="success")
    count: int = Field(ge=0, description="Total number of capabilities")
    capabilities: list[CapabilityListItem] = Field(
        default_factory=list,
        description="Filtered capability summaries",
    )


class CapabilityCategoryReference(BaseModel):
    """Hydrated category referenced by a capability."""

    id: str = Field(description="Category ID")
    title: str = Field(description="Category title")
    type: CapabilityCategoryType = Field(description="Category type")


class CapabilitySubcategoryReference(BaseModel):
    """Hydrated subcategory referenced by a capability."""

    id: str = Field(description="Subcategory ID")
    title: str = Field(description="Subcategory title")


class CapabilityNamedReference(BaseModel):
    """Best-effort hydrated named entity when only id/name data is available."""

    id: str = Field(description="Entity ID")
    name: str = Field(description="Entity display name")


class CapabilityAgentReference(BaseModel):
    """Hydrated full agent record referenced by a capability."""

    id: str = Field(description="Agent ID")
    created_by: str = Field(description="ID of the user who created the agent")
    created_at: str = Field(description="Timestamp when the agent was created")
    updated_at: str = Field(description="Timestamp when the agent was last updated")
    name: str = Field(description="Agent name")
    description: str = Field(description="Agent description")
    modality: str | None = Field(
        default=None,
        description="Agent modality in normalized input->output form.",
    )
    system_prompt: str = Field(description="Agent system prompt")
    llm_model: str | None = Field(
        default=None,
        description="Configured LLM model for the agent.",
    )
    model_details: dict | None = Field(
        default=None,
        description="Hydrated model document from ai-models-filtered when available.",
    )


class OctoCapabilityResponse(BaseModel):
    """Expanded capability payload used inside octo head responses."""

    id: str = Field(description="Capability ID")
    title: str = Field(description="Capability title")
    description: str = Field(description="Capability description")
    owner: str = Field(description="Capability owner or brand id")
    task_category: CapabilityCategoryReference | None = Field(
        default=None,
        description="Hydrated task category record when available.",
    )
    task_subcategory: CapabilitySubcategoryReference | None = Field(
        default=None,
        description="Hydrated task subcategory record when available.",
    )
    goal_category: CapabilityCategoryReference | None = Field(
        default=None,
        description="Hydrated goal category record when available.",
    )
    goal_subcategory: CapabilitySubcategoryReference | None = Field(
        default=None,
        description="Hydrated goal subcategory record when available.",
    )
    agent_orchestration_prompt: str = Field(
        description="Prompt describing how the capability's agents collaborate."
    )
    preview_assets: list[PreviewAsset] = Field(
        default_factory=list,
        description="Preview assets for the capability.",
    )
    agents_detail: list[CapabilityAgentReference] = Field(
        default_factory=list,
        description="Hydrated associated agent records.",
    )
    contributing_users: list[CapabilityNamedReference] = Field(
        default_factory=list,
        description="Best-effort hydrated contributing users.",
    )
    contributing_communities: list[CapabilityNamedReference] = Field(
        default_factory=list,
        description="Best-effort hydrated contributing communities.",
    )
    agents: int = Field(ge=0, description="Count of associated agents")
    collab_communities: int = Field(
        ge=0,
        description="Count of contributing communities",
    )
    knowledge_contributors: int = Field(
        ge=0,
        description="Count of contributing users",
    )
    is_added: bool = Field(
        default=True,
        description="Whether this capability is already linked to the octo head.",
    )


class CapabilityCategoryItem(BaseModel):
    """Category option payload for capability filters."""

    key: CapabilityCategoryType = Field(description="Category enum key")
    title: str = Field(description="Human-readable title")
    count: int = Field(ge=0, description="Number of capabilities in this category")


class CapabilityCategoriesResponse(BaseModel):
    """API response for capability categories listing."""

    status: str = Field(default="success")
    categories: list[CapabilityCategoryItem] = Field(
        default_factory=list,
        description="Available categories with counts",
    )
