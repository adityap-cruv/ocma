from datetime import datetime
from enum import StrEnum, auto
from typing import Optional

from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class OctoInteractionType(StrEnum):
    """How the agent surfaces its UI to the end user."""

    FULL_UI = auto()  # Renders a full managed UI component
    JAVASCRIPT = auto()  # Injected via JavaScript into the host page
    MCP = auto()  # Communicates through the Model Context Protocol


class FullUIState(StrEnum):
    """Display state of the full UI component."""

    MINIMIZED = auto()
    FLOATER = auto()
    TAB = auto()
    FULL_SCREEN = auto()


class FloaterPosition(StrEnum):
    """Screen corner in which the floating UI is anchored."""

    BOTTOM_LEFT = auto()
    BOTTOM_RIGHT = auto()
    TOP_LEFT = auto()
    TOP_RIGHT = auto()


class TabPosition(StrEnum):
    """Side of the screen on which the tab is mounted."""

    LEFT = auto()
    RIGHT = auto()


class ResponseComponent(StrEnum):
    """Renderable sections that can appear in an agent response."""

    VIDEOS = auto()
    LLM_TEXT = auto()
    ADS = auto()
    WIDGETS = auto()


# TODO enable disable of of components
# TODO make ordering optional

# ---------------------------------------------------------------------------
# UI state configs
# ---------------------------------------------------------------------------


class FloaterConfig(BaseModel):
    """Configuration for the floating overlay UI."""

    position: FloaterPosition = Field(
        default=FloaterPosition.BOTTOM_RIGHT,
        description="Screen corner where the floater is anchored.",
    )


class TabConfig(BaseModel):
    """Configuration for the slide-out tab UI."""

    position: TabPosition = Field(
        default=TabPosition.RIGHT,
        description="Side of the screen on which the tab appears.",
    )


class FullScreenConfig(BaseModel):
    """Configuration for the full-screen UI (reserved for future settings)."""

    ...


# ---------------------------------------------------------------------------
# Composite settings & placement
# ---------------------------------------------------------------------------


class FullUISettings(BaseModel):
    """Aggregated settings for all full-UI display modes."""

    default_state: FullUIState = Field(
        default=FullUIState.MINIMIZED,
        description=(
            "The UI state shown when the agent first responds. "
            "May be overridden dynamically by the agent."
        ),
    )
    floater_settings: Optional[FloaterConfig] = Field(
        default=None,
        description="Settings applied when the UI is in floater mode.",
    )
    tab_settings: Optional[TabConfig] = Field(
        default=None,
        description="Settings applied when the UI is in tab mode.",
    )
    full_screen_settings: Optional[FullScreenConfig] = Field(
        default=None,
        description="Settings applied when the UI is in full-screen mode.",
    )


class ComponentOrder(BaseModel):
    """Declares the relative display position of a single response component."""

    component: ResponseComponent
    order: int = Field(
        description=(
            "Display priority relative to other components. "
            "Lower values are rendered first."
        ),
    )


class OctoGPTPlacement(BaseModel):
    """Top-level configuration that controls how and where the agent is presented."""

    interaction_type: OctoInteractionType = Field(
        default=OctoInteractionType.FULL_UI,
        description="Determines which interaction mechanism is used to render the agent.",
    )
    settings: FullUISettings = Field(
        default_factory=FullUISettings,
        description="Settings applied to the selected interaction type.",
    )
    enabled_components: list[ResponseComponent] = Field(
        default_factory=list,
        description="List of response components that the agent is configured to display.",
    )
    component_order: list[ComponentOrder] = Field(
        default_factory=list,
        description="Ordered list controlling the layout of response components.",
    )
    in_chat_video_placement_id: Optional[str] = Field(
        default=None,
        description=(
            "Identifier for the in-chat video placement where the agent's video responses should be rendered. "
            "This is required if the agent has video enabled as a response component."
        ),
    )


# capabilities


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Supporting models
# ---------------------------------------------------------------------------


class Meta(BaseModel):
    """Shared audit and ownership metadata."""

    created_at: datetime = Field(description="Timestamp when the record was created.")
    updated_at: datetime = Field(description="Timestamp of the most recent update.")
    brand_id: Optional[str] = Field(
        default=None, description="Brand this record belongs to, if any."
    )


class PreviewAsset(BaseModel):
    """A single ordered media asset used to preview a capability."""

    media_url: str = Field(description="URL pointing to the media file.")
    mime_type: str = Field(
        description="MIME type of the media file (e.g. 'image/png')."
    )
    order: int = Field(
        description="Display position relative to other preview assets. Lower values appear first."
    )


# ---------------------------------------------------------------------------
# Contribution
# ---------------------------------------------------------------------------


class Contribution(BaseModel):
    """
    A media asset contributed by a user or community toward a generative placement.
    Tracks the asset's origin, format, and review status.
    """

    capability_id: str = Field(
        description="ID of the Capability this contribution is associated with."
    )
    media_url: str = Field(description="URL pointing to the contributed media file.")
    mime_type: str = Field(
        description="MIME type of the contributed file (e.g. 'video/mp4')."
    )
    size: int = Field(description="File size in bytes.")
    source: ContributionSource = Field(
        description="Whether the asset was submitted directly or via an indirect source."
    )
    status: ContributionStatus = Field(
        default=ContributionStatus.PENDING,
        description="Current review/ingestion status of the contribution.",
    )
    caption: Optional[str] = Field(
        default=None, description="Optional human-readable caption for the asset."
    )
    created_by: str = Field(
        description="ID of the user who submitted this contribution."
    )
    meta: Meta = Field(
        description="Audit metadata (timestamps, brand association, etc.)."
    )


# ---------------------------------------------------------------------------
# Capability taxonomy
# ---------------------------------------------------------------------------


class CapabilityCategory(BaseModel):
    """
    Top-level grouping for capabilities.
    Distinguishes between goal-oriented and task-oriented capability clusters.
    """

    id: str = Field(description="Unique identifier for this category.")
    type: CapabilityCategoryType = Field(
        description="Whether this category represents a goal or a discrete task."
    )
    title: str = Field(description="Human-readable name for the category.")


class CapabilitySubcategory(BaseModel):
    """A more specific grouping nested within a CapabilityCategory."""

    id: str = Field(description="Unique identifier for this subcategory.")
    category_id: str = Field(
        description="Foreign key referencing the parent CapabilityCategory."
    )
    title: str = Field(description="Human-readable name for the subcategory.")


# ---------------------------------------------------------------------------
# Capability
# ---------------------------------------------------------------------------


class Capability(BaseModel):
    """
    A discrete skill or function an agent can perform.
    Capabilities are categorised, previewed with media, and associated with
    agents, users, and communities that contribute to or use them.
    """

    title: str = Field(description="Short display name for the capability.")
    brand_id: str = Field(description="Brand that owns or published this capability.")
    description: str = Field(
        description="Full explanation of what the capability does."
    )

    category_id: str = Field(
        description="Foreign key referencing the capability's CapabilityCategory."
    )
    subcategory_id: Optional[str] = Field(
        default=None,
        description="Foreign key referencing the capability's CapabilitySubcategory, if applicable.",
    )

    preview_assets: list[PreviewAsset] = Field(
        default_factory=list,
        description="Ordered list of media assets shown as a preview of this capability.",
    )

    # Many-to-many relationships — stored as ID lists; joins resolved by the service layer.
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


class OctoHead(BaseModel):
    """A single headline or text snippet generated by the agent, optionally accompanied by a source attribution."""

    title: str = Field(description="The generated headline text.")
    brand_id: Optional[str] = Field(
        default=None, description="Brand associated with this headline, if any."
    )
    capabilities: list[str] = Field(
        default_factory=list,
        description="IDs of capabilities relevant to this headline.",
    )
    system_prompt: Optional[str] = Field(
        default=None,
        description="System prompt used to generate this headline, if applicable.",
    )
