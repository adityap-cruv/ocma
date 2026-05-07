from app.database.models import Field, MetaBaseModel
from src.category.enums import CapabilityCategoryType


class CapabilityCategory(MetaBaseModel):
    """
    Top-level grouping for capabilities.
    Distinguishes between goal-oriented and task-oriented capability clusters.
    """

    type: CapabilityCategoryType = Field(
        description="Whether this category represents a goal or a discrete task."
    )
    title: str = Field(description="Human-readable name for the category.")
    normalized_title: str = Field(
        description="Normalized lowercase title used to enforce uniqueness."
    )


class CapabilitySubcategory(MetaBaseModel):
    """A more specific grouping nested within a CapabilityCategory."""

    category_id: str = Field(
        description="Foreign key referencing the parent CapabilityCategory."
    )
    title: str = Field(description="Human-readable name for the subcategory.")
    normalized_title: str = Field(
        description="Normalized lowercase title used to enforce uniqueness within a category."
    )
