import re

from pydantic import field_validator

from app.database.models import Field, MetaBaseModel, BaseModel

_MODALITY_PATTERN = re.compile(
    r"^[a-z0-9]+(?:\+[a-z0-9]+)*->[a-z0-9]+(?:\+[a-z0-9]+)*$"
)

class BaseAgent(BaseModel):
    """
    Response model to be used by an LLM to generate a new Agent based on a user's request inside the context of a new Capability. The LLM should populate the fields of this model with appropriate values for the new Agent, which can then be created in the system and associated with the new Capability.
    """
    name: str = Field(description="A concise name for the new agent, summarizing its main function or role in relation to the capability.")
    description: str = Field(description="A detailed description of the new agent, explaining its purpose, how it works, and the value it provides to users in the context of the capability. This should be comprehensive enough to give a clear understanding of the agent's function and its relationship to the capability.")
    modality: str = Field(
        default=None,
        description="The modality of the agent, such as 'text', 'voice', 'image', etc., which indicates the primary mode of interaction or output for the agent, in format: <input-modiality-1>+<input-modiality-2>-><output-modality-1>+<output-modality-2> (e.g. 'text->text' for a text-based agent, 'voice->text' for a voice input agent that provides text responses, 'text+image->image' for an agent that takes text and image inputs and generates image outputs, etc.)"
    )
    system_prompt: str = Field(description="The system prompt that defines the agent's behavior, instructions, and guidelines for interacting with users. This should be crafted to ensure the agent operates effectively within the scope of the capability and provides a positive user experience.")
    llm_model: str = Field(
        default=None,
        description="The specific LLM model that the agent should use, use the ai-model-lookup tool to find the most appropriate model based on the agent's requirements and capabilities (e.g. 'gpt-4', 'gpt-5.1', 'custom-fine-tuned-model', etc.)"
    )

    @field_validator("modality")
    @classmethod
    def validate_modality(cls, value: str | None) -> str | None:
        if value is None:
            return value

        normalized = value.strip().lower()
        if not _MODALITY_PATTERN.fullmatch(normalized):
            raise ValueError(
                "modality must match <input>-><output> or <input1>+<input2>-><output> format"
            )
        return normalized

class Agent(MetaBaseModel, BaseAgent):
    """
    An Agent represents a discrete entity that can perform tasks, interact with users, and contribute to the functionality of a Capability. Agents are defined by their name, description, modality, system prompt, and the LLM model they use. They can be associated with one or more Capabilities and can work together with other Agents to achieve complex outcomes for users.
    """
    ...
