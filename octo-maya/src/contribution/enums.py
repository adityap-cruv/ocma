from enum import StrEnum, auto


class ContributionSource(StrEnum):
    """Whether the asset was provided directly by the contributor or via a third party."""

    DIRECT = auto()
    INDIRECT = auto()


class ContributionStatus(StrEnum):
    """Lifecycle stage of a contributed asset."""

    PENDING = auto()  # Submitted, awaiting review
    ACCEPTED = auto()  # Approved, not yet processed
    INGESTED = auto()  # Processed and available for use
    REJECTED = auto()  # Declined after review
