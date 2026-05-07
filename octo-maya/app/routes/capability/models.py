from pydantic import BaseModel, Field

from src.capability.models import CapabilityGenerationResponse, OctoCapabilityResponse
from src.capability.models import PreviewAsset
from src.category.enums import CapabilityCategoryType


class CapabilityDraftGenerationRequest(BaseModel):
    """Request payload for generating a single capability draft."""

    prompt: str = Field(
        min_length=1,
        description="User prompt describing the capability they want to create.",
    )
    model: str = Field(
        default="openai/gpt-oss-120b",
        description="OpenRouter model identifier for the capability planner.",
    )


class CapabilitySaveApprovedRequest(BaseModel):
    """Frontend-approved draft payload to persist."""

    brand_id: str = Field(min_length=1, description="Brand ID to persist against.")
    created_by: str = Field(
        min_length=1,
        description="User ID or frontend-provided actor identifier.",
    )
    capability: CapabilityGenerationResponse = Field(
        description="User-reviewed capability draft to save."
    )


class SavedCategoryReference(BaseModel):
    """Summary of a created or reused category."""

    id: str = Field(description="Persisted category ID.")
    title: str = Field(description="Stored category title.")
    type: CapabilityCategoryType = Field(description="Category type.")
    reused: bool = Field(description="Whether the category already existed.")


class SavedSubcategoryReference(BaseModel):
    """Summary of a created or reused subcategory."""

    id: str = Field(description="Persisted subcategory ID.")
    title: str = Field(description="Stored subcategory title.")
    category_id: str = Field(description="Parent category ID.")
    reused: bool = Field(description="Whether the subcategory already existed.")


class SavedAgentReference(BaseModel):
    """Summary of a created agent."""

    id: str = Field(description="Persisted agent ID.")
    name: str = Field(description="Stored agent name.")


class SavedOctoHeadReference(BaseModel):
    """Summary of a created or updated octo head."""

    id: str = Field(description="Persisted octo head ID.")
    brand_id: str = Field(description="Brand ID owning this octo head.")
    title: str = Field(description="Stored octo head title.")
    capability_ids: list[str] = Field(
        default_factory=list,
        description="Capability IDs currently linked to this octo head.",
    )
    reused: bool = Field(description="Whether an existing octo head was updated.")


class OctoHeadDetailReference(BaseModel):
    """Octo head summary returned by detail fetch endpoints."""

    id: str = Field(description="Persisted octo head ID.")
    title: str = Field(description="Stored octo head title.")
    reused: bool = Field(description="Whether the octo head already existed.")


class CapabilitySaveApprovedResponse(BaseModel):
    """Identifiers returned after persisting an approved capability draft."""

    status: str = Field(default="success")
    capability_id: str = Field(description="Persisted capability ID.")
    task_category: SavedCategoryReference = Field(description="Saved task category.")
    task_subcategory: SavedSubcategoryReference = Field(
        description="Saved task subcategory."
    )
    goal_category: SavedCategoryReference = Field(description="Saved goal category.")
    goal_subcategory: SavedSubcategoryReference = Field(
        description="Saved goal subcategory."
    )
    agents: list[SavedAgentReference] = Field(
        default_factory=list,
        description="Created agent records associated with the capability.",
    )
    octo_head: SavedOctoHeadReference = Field(
        description="Created or updated octo head linked to the saved capability."
    )


class CapabilityOctoHeadMutationRequest(BaseModel):
    """Payload for linking or unlinking a capability from an octo head."""

    brand_id: str = Field(min_length=1, description="Brand ID owning the octo head.")
    capability_id: str = Field(
        min_length=1,
        description="Capability ID to add or remove from the octo head.",
    )
    created_by: str = Field(
        default="system",
        min_length=1,
        description="Actor performing the octo head mutation.",
    )


class CapabilityOctoHeadMutationResponse(BaseModel):
    """Response for add/remove octo head capability mutations."""

    status: str = Field(default="success")
    action: str = Field(description="Mutation action applied to the octo head.")
    capability_id: str = Field(description="Capability affected by the mutation.")
    octo_head: SavedOctoHeadReference = Field(
        description="Updated octo head summary after the mutation."
    )


class OctoHeadByBrandResponse(BaseModel):
    """Response for fetching a brand's octo head with hydrated capabilities."""

    status: str = Field(default="success")
    octo_head: OctoHeadDetailReference = Field(description="Octo head summary.")
    capabilities: list[OctoCapabilityResponse] = Field(
        default_factory=list,
        description="Capabilities currently linked to the octo head.",
    )


class CapabilityEditEntity(BaseModel):
    """Generic ID + name payload used by edit page selectors."""

    id: str = Field(description="Entity identifier.")
    name: str = Field(description="Entity display name.")


class CapabilityEditPageData(BaseModel):
    """Hydrated payload for the capability edit page."""

    id: str = Field(description="Capability ID.")
    title: str = Field(description="Capability title.")
    description: str = Field(description="Capability description.")
    owner: str = Field(description="Capability owner or brand id.")
    likes: int = Field(default=0, ge=0, description="Capability likes.")
    followings: int = Field(default=0, ge=0, description="Capability followings.")
    domains: int = Field(default=0, ge=0, description="Capability domains/reach.")
    protected_last_months: int = Field(
        default=0,
        ge=0,
        description="Capability protected metric over recent months.",
    )
    is_published: bool = Field(default=False, description="Whether capability is published.")
    is_cloned: bool = Field(default=False, description="Whether capability was cloned.")
    preview_assets: list[PreviewAsset] = Field(
        default_factory=list,
        description="Ordered media assets used in capability preview.",
    )
    agents: list[CapabilityEditEntity] = Field(
        default_factory=list,
        description="Selected agents linked to this capability.",
    )
    collab_communities: list[CapabilityEditEntity] = Field(
        default_factory=list,
        description="Selected collaborating communities for this capability.",
    )
    knowledge_contributors: list[CapabilityEditEntity] = Field(
        default_factory=list,
        description="Selected knowledge contributors for this capability.",
    )


class CapabilityEditSuggestions(BaseModel):
    """Suggested selectable entities shown on the capability edit page."""

    agents: list[CapabilityEditEntity] = Field(
        default_factory=list,
        description="Suggested agents available to add.",
    )
    collab_communities: list[CapabilityEditEntity] = Field(
        default_factory=list,
        description="Suggested collaborating communities to add.",
    )
    knowledge_contributors: list[CapabilityEditEntity] = Field(
        default_factory=list,
        description="Suggested knowledge contributors to add.",
    )


class CapabilityEditPageResponse(BaseModel):
    """Response payload for loading capability edit page data."""

    status: str = Field(default="success")
    capability: CapabilityEditPageData = Field(description="Current capability edit payload.")
    suggestions: CapabilityEditSuggestions = Field(
        description="Suggested entities for quick add actions.",
    )


class CapabilityEditUpdateRequest(BaseModel):
    """Patch payload for capability edit page updates."""

    title: str | None = Field(
        default=None,
        description="Updated capability title.",
    )
    description: str | None = Field(
        default=None,
        description="Updated capability description.",
    )
    preview_assets: list[PreviewAsset] | None = Field(
        default=None,
        description="Updated ordered preview assets.",
    )
    agent_ids: list[str] | None = Field(
        default=None,
        description="Updated agent IDs linked to this capability.",
    )
    contributing_community_ids: list[str] | None = Field(
        default=None,
        description="Updated contributing community IDs.",
    )
    collab_community_names: list[str] | None = Field(
        default=None,
        description="Updated collaborating community display names.",
    )
    contributing_user_ids: list[str] | None = Field(
        default=None,
        description="Updated knowledge contributor user IDs.",
    )
    knowledge_contributor_names: list[str] | None = Field(
        default=None,
        description="Updated knowledge contributor display names.",
    )
