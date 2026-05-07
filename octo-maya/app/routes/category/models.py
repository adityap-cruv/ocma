from pydantic import BaseModel, Field
from src.category.enums import CapabilityCategoryType


class SubcategoryListItem(BaseModel):
    """Subcategory payload nested under a category."""

    id: str = Field(description="Subcategory document id")
    category_id: str = Field(description="Parent category document id")
    title: str = Field(description="Subcategory title")


class CategoryListItem(BaseModel):
    """Category payload returned by category listing APIs."""

    id: str = Field(description="Category document id")
    type: CapabilityCategoryType = Field(description="Category type")
    title: str = Field(description="Category title")
    subcategories: list[SubcategoryListItem] = Field(
        default_factory=list,
        description="Subcategories nested under this category.",
    )


class CategoryListResponse(BaseModel):
    """List response payload for category APIs."""

    status: str = Field(default="success")
    count: int = Field(ge=0)
    categories: list[CategoryListItem] = Field(default_factory=list)
