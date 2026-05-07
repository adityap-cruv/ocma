from datetime import datetime
from typing import Optional

from app.database.models import Field, MetaBaseModel
from contribution.enums import ContributionSource, ContributionStatus


class Contribution(MetaBaseModel):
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
