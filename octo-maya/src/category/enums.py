from enum import StrEnum, auto


class CapabilityCategoryType(StrEnum):
    """Broad classification of what a capability enables the user to do."""

    GOAL = auto()  # Outcome-oriented (e.g. "Grow my audience")
    TASK = auto()  # Action-oriented (e.g. "Write a caption")
