from datetime import datetime

from pydantic import BaseModel, Field


class MetaBaseModel(BaseModel):
    """
    Base model that includes common metadata fields.
    All database models should inherit from this to ensure consistent tracking of creation/update times and brand association.
    """

    brand_id: str = Field(
        default=None, description="Brand this record belongs to, if any."
    )
    created_by: str = Field(description="ID of the user who created this record.")

    created_at: datetime = Field(description="Timestamp when the record was created.")
    updated_at: datetime = Field(description="Timestamp of the most recent update.")
