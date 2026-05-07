import asyncio
import copy
import json
import logging
import re
from datetime import datetime, timezone, timedelta
from pathlib import Path
from time import monotonic
from typing import Any, Awaitable, Callable, Optional
from uuid import uuid4

import httpx
import sentry_sdk
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from pymongo import ASCENDING, DESCENDING

from app.database import db
from config import OPENROUTER_API_KEY
from src.agent.models import Agent
from src.capability.models import (
    Capability,
    CapabilityAgentReference,
    CapabilityCategoryReference,
    CapabilityGenerationResponse,
    CapabilityListItem,
    CapabilityListResponse,
    CapabilityNamedReference,
    CapabilitySubcategoryReference,
    OctoCapabilityResponse,
)
from src.category.enums import CapabilityCategoryType
from src.category.models import CapabilityCategory, CapabilitySubcategory
from src.octo_head.models import OctoHead
from src.repositories.llms.models import AIModel
from src.repositories.llms.services import (
    DEFAULT_SQL_AGENT_MODEL,
    OPENROUTER_URL,
    answer_models_sql_agent,
)
from .models import (
    CapabilityDraftGenerationRequest,
    CapabilityEditEntity,
    CapabilityEditPageData,
    CapabilityEditPageResponse,
    CapabilityEditSuggestions,
    CapabilityEditUpdateRequest,
    CapabilityOctoHeadMutationRequest,
    CapabilityOctoHeadMutationResponse,
    OctoHeadByBrandResponse,
    CapabilitySaveApprovedRequest,
    CapabilitySaveApprovedResponse,
    OctoHeadDetailReference,
    SavedAgentReference,
    SavedCategoryReference,
    SavedOctoHeadReference,
    SavedSubcategoryReference,
)

router = APIRouter(prefix="/capabilities", tags=["Capabilities"])
logger = logging.getLogger(__name__)

CAPABILITY_AGENT_MAX_ITERATIONS = 8
CAPABILITY_STREAM_RETRIES = 2
CAPABILITY_TOTAL_TIMEOUT_SECONDS = 300
CAPABILITY_RENDER_MODEL = "openai/gpt-4o-mini"
SORT_FIELD_MAP = {
    "title": "title",
    "owner": "brand_id",
    "agents": "agents",
    "collab_communities": "collab_communities",
    "knowledge_contributors": "knowledge_contributors",
    "likes": "likes",
    "protected_last_months": "protected_last_months",
    "domains": "domains",
    "followings": "followings",
    "created_at": "created_at",
    "updated_at": "updated_at",
}
DEBUG_TRACE_DIR = Path(__file__).resolve().parents[3] / "@_debug_logs"


class ModelLookupStructuredResponse(BaseModel):
    primary_model: str = Field(
        description="Best-fit model identifier for the requested agent."
    )
    backup_model: str | None = Field(
        default=None,
        description="Optional backup model identifier if the first choice is unavailable.",
    )
    reasoning: str = Field(
        description="Short explanation of why the selected model fits the requested agent."
    )


class InvalidAgentModelReference(BaseModel):
    agent_name: str
    llm_model: str


def _strip_code_fence(payload: str) -> str:
    text = payload.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines:
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def _append_debug_trace(trace_id: str, section: str, payload: Any):
    try:
        DEBUG_TRACE_DIR.mkdir(parents=True, exist_ok=True)
        log_path = DEBUG_TRACE_DIR / f"capability_trace_{trace_id}.txt"
        timestamp = datetime.now(timezone.utc).isoformat()
        if isinstance(payload, str):
            rendered = payload
        else:
            rendered = json.dumps(payload, ensure_ascii=False, indent=2, default=str)
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(f"\n[{timestamp}] {section}\n{rendered}\n")
    except Exception:
        logger.exception("Failed to append capability debug trace trace_id=%s", trace_id)


def _sse_event(event: str, payload: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload)}\n\n"


def _tag_payload(payload: dict[str, Any], **tags: Any) -> dict[str, Any]:
    tagged = dict(payload)
    tagged.update(tags)
    return tagged


def _remaining_timeout_seconds(deadline: datetime, default_seconds: float) -> float:
    remaining = (deadline - datetime.now(timezone.utc)).total_seconds()
    if remaining <= 0:
        raise TimeoutError("Overall deadline exceeded")
    return max(0.1, min(default_seconds, remaining))


def _normalize_title(value: str) -> str:
    normalized = re.sub(r"\s+", " ", value).strip()
    if not normalized:
        raise HTTPException(422, "title values cannot be empty")
    return normalized


def _normalize_taxonomy_key(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().lower()


def _case_insensitive_exact(field: str, value: str) -> dict[str, Any]:
    return {field: {"$regex": f"^{re.escape(value)}$", "$options": "i"}}


def _response_format_for_capability_draft() -> dict[str, Any]:
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "capability_generation_response",
            "strict": True,
            "schema": _openrouter_strict_schema(
                CapabilityGenerationResponse.model_json_schema()
            ),
        },
    }


def _render_capability_tool_caption() -> str:
    return "I'm rendering the capability draft"


def _openrouter_strict_schema(schema: dict[str, Any]) -> dict[str, Any]:
    normalized = copy.deepcopy(schema)

    def visit(node: Any):
        if isinstance(node, dict):
            node_type = node.get("type")
            properties = node.get("properties")
            if node_type == "object" and isinstance(properties, dict):
                node["required"] = list(properties.keys())
                node.setdefault("additionalProperties", False)
                for child in properties.values():
                    visit(child)

            if isinstance(node.get("items"), dict):
                visit(node["items"])

            for composite_key in ("anyOf", "allOf", "oneOf"):
                values = node.get(composite_key)
                if isinstance(values, list):
                    for child in values:
                        visit(child)

            for defs_key in ("$defs", "definitions"):
                defs = node.get(defs_key)
                if isinstance(defs, dict):
                    for child in defs.values():
                        visit(child)
        elif isinstance(node, list):
            for child in node:
                visit(child)

    visit(normalized)
    return normalized


def _extract_text_fragment(value: Any) -> str:
    parts: list[str] = []

    def walk(node: Any):
        if isinstance(node, str):
            parts.append(node)
            return
        if isinstance(node, list):
            for item in node:
                walk(item)
            return
        if isinstance(node, dict):
            for key in ("text", "content", "reasoning", "summary"):
                if key in node:
                    walk(node[key])
            return

    walk(value)
    return "".join(parts)


def _coerce_capability_draft(content: str) -> CapabilityGenerationResponse:
    normalized = _strip_code_fence(content)
    try:
        return CapabilityGenerationResponse.model_validate_json(normalized)
    except Exception as primary_exc:
        candidate_positions = [idx for idx, char in enumerate(normalized) if char == "{"]
        last_exc = primary_exc
        for start in reversed(candidate_positions):
            candidate = normalized[start:].strip()
            try:
                return CapabilityGenerationResponse.model_validate_json(candidate)
            except Exception as exc:
                last_exc = exc
                continue
        raise last_exc


def _extract_reasoning_fragment(delta: dict[str, Any]) -> str:
    for key in ("reasoning", "reasoning_text", "reasoning_details"):
        if key in delta:
            text = _extract_text_fragment(delta[key])
            if text:
                return text
    return ""


def _extract_content_fragment(delta: dict[str, Any]) -> str:
    if "content" not in delta:
        return ""
    value = delta.get("content")
    if isinstance(value, str):
        return value
    return _extract_text_fragment(value)


def _coerce_model_lookup_response(content: str) -> ModelLookupStructuredResponse:
    normalized = _strip_code_fence(content)
    try:
        return ModelLookupStructuredResponse.model_validate_json(normalized)
    except Exception as primary_exc:
        candidate_positions = [idx for idx, char in enumerate(normalized) if char == "{"]
        last_exc = primary_exc
        for start in reversed(candidate_positions):
            candidate = normalized[start:].strip()
            try:
                return ModelLookupStructuredResponse.model_validate_json(candidate)
            except Exception as exc:
                last_exc = exc
                continue
        raise last_exc


async def _find_invalid_agent_model_references(
    draft: CapabilityGenerationResponse,
) -> list[InvalidAgentModelReference]:
    # Model-id validation has been intentionally disabled.
    return []


def _invalid_agent_model_instruction(
    invalid_references: list[InvalidAgentModelReference],
) -> str:
    unique_model_ids = sorted(
        {reference.llm_model for reference in invalid_references if reference.llm_model}
    )
    invalid_pairs = ", ".join(
        f"{reference.agent_name}={reference.llm_model or '<missing>'}"
        for reference in invalid_references
    )
    return (
        "The rendered capability draft used llm_model values that do not exist in the "
        f"ai-models-filtered collection by id. Invalid agent assignments: {invalid_pairs}. "
        f"Invalid model ids: {', '.join(unique_model_ids) if unique_model_ids else '<missing>'}. "
        "Do not invent or guess model ids. Either call ai_model_lookup again with one consolidated "
        "question covering every unresolved agent model need and then call render_capability again "
        "with only real ai-models-filtered.id values, or, if no relevant real model exists, decline "
        "the capability request to the user with a concise explanation."
    )


def _tool_caption_from_lookup_question(question: str) -> str:
    normalized = re.sub(r"\s+", " ", question).strip()
    if not normalized:
        return "I'm choosing a model"

    if len(normalized) > 72:
        normalized = f"{normalized[:69].rstrip()}..."
    return f"I'm choosing a model for {normalized}".strip()


def _is_suspicious_model_id(value: str | None) -> tuple[bool, str]:
    normalized = str(value or "").strip()
    if not normalized:
        return True, "empty_model_id"
    lowered = normalized.lower()
    if "run_mongo_query" in lowered:
        return True, "tool_name_returned_as_model"
    if lowered.startswith("functions."):
        return True, "function_namespace_returned_as_model"
    if lowered in {"analysis", "tool", "function", "2", "none", "null"}:
        return True, "placeholder_or_non_model_token"
    if " " in normalized:
        return True, "contains_whitespace"
    return False, "ok"


async def _lookup_ai_model(
    question: str,
    event_callback: Callable[[str, dict[str, Any]], Awaitable[None]] | None = None,
    overall_deadline: datetime | None = None,
    debug_trace_id: str | None = None,
) -> dict[str, Any]:
    if debug_trace_id:
        _append_debug_trace(
            debug_trace_id,
            "lookup.request",
            {"question": question},
        )
    recommendation = await answer_models_sql_agent(
        question=question,
        model=DEFAULT_SQL_AGENT_MODEL,
        system_prompt_appendix=(
            "You are answering for another planning agent, not for an end user. "
            "Never ask the user for more input. Never say you are ready to help. "
            "Use the available tools to inspect model data first. "
            "After you have enough data, return a structured recommendation object only."
        ),
        event_callback=event_callback,
        overall_deadline=overall_deadline,
        debug_trace_id=debug_trace_id,
        response_format={
            "type": "json_schema",
            "json_schema": {
                "name": "model_lookup_structured_response",
                "strict": True,
                "schema": _openrouter_strict_schema(
                    ModelLookupStructuredResponse.model_json_schema()
                ),
            },
        },
    )
    try:
        structured = _coerce_model_lookup_response(recommendation)
    except Exception as exc:
        if debug_trace_id:
            _append_debug_trace(
                debug_trace_id,
                "lookup.invalid_structured_response",
                {"raw_recommendation": recommendation, "error": str(exc)},
            )
        logger.error(
            "Model lookup tool returned invalid structured response: %s",
            recommendation,
        )
        raise RuntimeError("Model lookup tool did not return valid structured JSON") from exc

    suspicious_primary, suspicious_primary_reason = _is_suspicious_model_id(
        structured.primary_model
    )
    suspicious_backup, suspicious_backup_reason = _is_suspicious_model_id(
        structured.backup_model
    )
    if suspicious_primary:
        if debug_trace_id:
            _append_debug_trace(
                debug_trace_id,
                "lookup.suspicious_model_identifiers",
                {
                    "raw_recommendation": recommendation,
                    "primary_model": structured.primary_model,
                    "primary_reason": suspicious_primary_reason,
                    "backup_model": structured.backup_model,
                    "backup_reason": suspicious_backup_reason,
                },
            )
        logger.error(
            "Model lookup tool returned suspicious primary_model=%s reason=%s backup_model=%s backup_reason=%s recommendation=%s",
            structured.primary_model,
            suspicious_primary_reason,
            structured.backup_model,
            suspicious_backup_reason,
            recommendation,
        )
        raise RuntimeError("Model lookup tool returned suspicious model identifiers")

    result = {
        "primary_model": structured.primary_model,
        "backup_model": structured.backup_model,
        "reasoning": structured.reasoning,
        "recommendation": structured.model_dump_json(),
    }
    if debug_trace_id:
        _append_debug_trace(debug_trace_id, "lookup.result", result)
    return result


async def _render_capability_draft(
    rough_json: str,
    overall_deadline: datetime | None = None,
    debug_trace_id: str | None = None,
) -> CapabilityGenerationResponse:
    normalized_rough_json = rough_json.strip()
    if not normalized_rough_json:
        raise RuntimeError("render_capability tool requires rough_json")
    if debug_trace_id:
        _append_debug_trace(
            debug_trace_id,
            "render.request",
            {"rough_json": normalized_rough_json},
        )

    headers = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": CAPABILITY_RENDER_MODEL,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You render capability drafts into the exact response schema. "
                    "The user input will be rough JSON or pseudo-JSON describing a capability plan. "
                    "Preserve the intended meaning, normalize the fields, and return exactly one "
                    "valid capability draft matching the response schema. "
                    "Do not add markdown, commentary, or extra fields."
                ),
            },
            {
                "role": "user",
                "content": (
                    "Render this rough capability config into the final schema.\n\n"
                    f"{normalized_rough_json}"
                ),
            },
        ],
        "response_format": _response_format_for_capability_draft(),
        "temperature": 0.1,
    }

    logger.info(
        "Capability render tool request model=%s rough_json_preview=%s",
        CAPABILITY_RENDER_MODEL,
        re.sub(r"\s+", " ", normalized_rough_json)[:320],
    )

    request_timeout_seconds = _remaining_timeout_seconds(
        overall_deadline,
        30.0,
    )
    async with httpx.AsyncClient() as client:
        response = await client.post(
            OPENROUTER_URL,
            headers=headers,
            json=payload,
            timeout=httpx.Timeout(
                request_timeout_seconds,
                read=request_timeout_seconds,
                connect=min(10.0, request_timeout_seconds),
            ),
        )
        if response.status_code >= 400:
            if debug_trace_id:
                _append_debug_trace(
                    debug_trace_id,
                    "render.provider_error",
                    {"status_code": response.status_code, "body": response.text},
                )
            logger.error(
                "Capability render tool failed status=%s body=%s",
                response.status_code,
                response.text,
            )
            raise RuntimeError("Capability render tool request failed")

        try:
            body = response.json()
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise RuntimeError("Capability render tool returned invalid provider payload") from exc

    try:
        draft = _coerce_capability_draft(str(content or ""))
    except Exception as exc:
        if debug_trace_id:
            _append_debug_trace(
                debug_trace_id,
                "render.invalid_structured_response",
                {"raw_content": content, "error": str(exc)},
            )
        logger.error(
            "Capability render tool returned invalid structured JSON: %s",
            content,
        )
        raise RuntimeError("Capability render tool returned invalid structured JSON") from exc

    logger.info(
        "Capability render tool parsed draft title=%s agents=%s",
        draft.title,
        len(draft.agents),
    )
    if debug_trace_id:
        _append_debug_trace(
            debug_trace_id,
            "render.result",
            draft.model_dump(mode="json"),
        )
    return draft


def _build_capability_generation_tools() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": "ai_model_lookup",
                "description": (
                    "Get the best-fit LLM recommendation for planned agents. "
                    "Prefer one consolidated lookup after you have planned all agents. "
                    "In one question, describe all agent roles, modalities, and tradeoffs so you can reuse the answer across the capability when possible."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "question": {
                            "type": "string",
                            "description": (
                                "Detailed natural-language description of the planned agent set, "
                                "including roles, modalities, constraints, tradeoffs, and which agents may share the same model."
                            ),
                        }
                    },
                    "required": ["question"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "render_capability",
                "description": (
                    "Render the final capability draft for the frontend from a rough JSON capability config. "
                    "Use this after you have finished planning the capability and selected llm_model values "
                    "for the agents. This tool returns the final capability draft shown to the user."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "rough_json": {
                            "type": "string",
                            "description": (
                                "A rough JSON or pseudo-JSON object describing the complete planned capability, "
                                "including title, description, task, sub_task, goal, sub_goal, "
                                "agent_orchestration_prompt, and agents. task, sub_task, goal, and sub_goal "
                                "must be human-readable Title Case text."
                            ),
                        }
                    },
                    "required": ["rough_json"],
                },
            },
        },
    ]


def _forced_tool_choice(tool_name: str) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {"name": tool_name},
    }


def _tools_for_iteration(forced_tool_name: str | None) -> list[dict[str, Any]]:
    tools = _build_capability_generation_tools()
    if forced_tool_name is None:
        return tools
    return [
        tool
        for tool in tools
        if (tool.get("function") or {}).get("name") == forced_tool_name
    ] or tools


def _build_capability_generation_system_prompt() -> str:
    return (
        "You are a helpful AI assistant operating inside the capabilities workflow. "
        "The user may ask for different kinds of help, including: "
        "creating a new capability, questions about LLM models, or general conversation. "
        "Do not force every request into a capability draft. "
        "First determine the user's actual intent, then choose the appropriate behavior. "
        "If the user wants to create a new capability, act as the planner, not the final renderer. "
        "For capability creation: use concise, user-facing titles and descriptions. "
        "task and sub_task must be short, human-readable Title Case labels with at most 3 words each. "
        "goal and sub_goal must be short, human-readable Title Case labels with at most 3 words each. "
        "Do not use lowercase slug text, snake_case, kebab-case, or machine-style tags for task, sub_task, goal, or sub_goal. "
        "Good examples: 'Video Repurposing', 'Clip Planning', 'Audience Growth', 'Short Reach'. "
        "Create the minimum number of agents needed to deliver the capability well. "
        "Plan the full capability first before calling tools. "
        "Every generated agent must have a concrete system prompt with clear responsibilities. "
        "Every generated agent must include an llm_model chosen using information from the ai_model_lookup tool. "
        "Prefer a single consolidated ai_model_lookup call for the whole capability after all agents are planned. "
        "Your lookup question should ask for the different model needs across the planned agents in one prompt. "
        "Do not call ai_model_lookup repeatedly for minor wording variations of the same need. "
        "Reuse one recommended model across multiple agents when it is a good fit. "
        "Only make additional ai_model_lookup calls if the capability clearly requires materially different model classes that cannot share a recommendation. "
        "Use exact returned model IDs in llm_model. "
        "Every llm_model must exist as an id in the ai-models-filtered collection. "
        "If your chosen llm_model values are rejected because they do not exist, either run ai_model_lookup again to find real ids or decline the request with a concise explanation. "
        "Modality must reflect the real media the agent understands and produces, not the transport wrapper. "
        "If an agent analyzes image content, use image as an input modality even if the image may be referenced by URL. "
        "If an agent listens to spoken content, use audio or voice as an input modality. "
        "If an agent writes copy, plans, stories, or descriptions, its output modality should usually include text. "
        "Examples: image captioner=image->text, story writer=text->text, image editor=text+image->image. "
        "The agent_orchestration_prompt must explicitly state which agent receives user input first, "
        "what each subsequent handoff contains, and the completion condition. "
        "For multi-agent capabilities, your consolidated ai_model_lookup question should enumerate each planned agent, "
        "its modality, whether it can share a model with another agent, and any budget or quality tradeoffs. "
        "When the user is asking to create a new capability, you must call render_capability "
        "with a rough JSON object for the full capability draft. "
        "Do not try to return the final draft directly in assistant text. "
        "The render_capability tool is what produces the final capability draft shown on the frontend. "
        "If the user is asking about LLM models, pricing, quality, speed, cheap options, or top models, "
        "use ai_model_lookup when it will materially improve the answer, then answer naturally in assistant text. "
        "If the user is making general conversation or asking something that does not need these tools, "
        "answer naturally in assistant text without forcing tool use. "
        "Use the tools only when they fit the request."
    )


def stream_capability_draft_sse(
    prompt: str,
    model: str,
):
    async def event_generator():
        trace_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "_" + uuid4().hex[:8]
        if not OPENROUTER_API_KEY:
            yield _sse_event("error", {"message": "OPENROUTER_API_KEY is not configured"})
            yield _sse_event("done", {"status": "failed"})
            return

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": _build_capability_generation_system_prompt()},
            {"role": "user", "content": prompt},
        ]
        lookup_calls = 0
        valid_lookup_calls = 0
        forced_tool_name: str | None = None
        lookup_question_counts: dict[str, int] = {}

        headers = {
            "Authorization": f"Bearer {OPENROUTER_API_KEY}",
            "Content-Type": "application/json",
        }
        timeout = httpx.Timeout(120.0, read=120.0, connect=30.0)
        use_model = model or DEFAULT_SQL_AGENT_MODEL
        deadline = datetime.now(timezone.utc) + timedelta(
            seconds=CAPABILITY_TOTAL_TIMEOUT_SECONDS
        )

        logger.info(
            "Capability stream init trace_id=%s prompt=%s model=%s",
            trace_id,
            re.sub(r"\s+", " ", prompt).strip()[:220],
            use_model,
        )
        _append_debug_trace(
            trace_id,
            "capability.init",
            {"prompt": prompt, "model": use_model, "messages": messages},
        )

        yield _sse_event("start", {"status": "started", "model": use_model})
        yield _sse_event(
            "status",
            _tag_payload({"message": "Understanding your request"}, source="parent"),
        )

        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                for iteration in range(CAPABILITY_AGENT_MAX_ITERATIONS):
                    if datetime.now(timezone.utc) >= deadline:
                        logger.warning(
                            "Capability stream overall timeout prompt=%s model=%s iteration=%s",
                            re.sub(r"\s+", " ", prompt).strip()[:220],
                            use_model,
                            iteration + 1,
                        )
                        yield _sse_event(
                            "error",
                            {
                                "message": (
                                    f"Capability generation exceeded {CAPABILITY_TOTAL_TIMEOUT_SECONDS} seconds"
                                )
                            },
                        )
                        yield _sse_event("done", {"status": "failed"})
                        return

                    payload = {
                        "model": use_model,
                        "messages": messages,
                        "tools": _tools_for_iteration(forced_tool_name),
                        "tool_choice": (
                            _forced_tool_choice(forced_tool_name)
                            if forced_tool_name
                            else "auto"
                        ),
                        "temperature": 0.2,
                        "reasoning": {"exclude": False},
                        "stream": True,
                        "parallel_tool_calls": False,
                    }

                    logger.info(
                            "Capability stream iteration=%s trace_id=%s messages=%s forced_tool_name=%s lookup_calls=%s tool_choice=%s",
                            iteration + 1,
                            trace_id,
                            len(messages),
                            forced_tool_name,
                        lookup_calls,
                        payload["tool_choice"],
                    )
                    _append_debug_trace(
                        trace_id,
                        "capability.iteration_request",
                        {
                            "iteration": iteration + 1,
                            "forced_tool_name": forced_tool_name,
                            "lookup_calls": lookup_calls,
                            "payload": payload,
                        },
                    )

                    stream_success = False
                    content_parts: list[str] = []
                    tool_calls_acc: dict[int, dict[str, Any]] = {}
                    role = "assistant"

                    for attempt in range(CAPABILITY_STREAM_RETRIES):
                        try:
                            request_timeout_seconds = _remaining_timeout_seconds(
                                deadline,
                                20.0,
                            )
                            logger.info(
                                "Capability stream attempt=%s/%s iteration=%s request_timeout_seconds=%.2f",
                                attempt + 1,
                                CAPABILITY_STREAM_RETRIES,
                                iteration + 1,
                                request_timeout_seconds,
                            )
                            attempt_content_parts: list[str] = []
                            attempt_tool_calls_acc: dict[int, dict[str, Any]] = {}
                            attempt_role = "assistant"
                            async with client.stream(
                                "POST",
                                OPENROUTER_URL,
                                headers=headers,
                                json=payload,
                                timeout=httpx.Timeout(
                                    request_timeout_seconds,
                                    read=request_timeout_seconds,
                                    connect=min(10.0, request_timeout_seconds),
                                ),
                            ) as response:
                                if response.status_code >= 400:
                                    resp_text = await response.aread()
                                    logger.error(
                                        "Capability generation stream failed status=%s body=%s",
                                        response.status_code,
                                        resp_text.decode("utf-8", errors="ignore"),
                                    )
                                    yield _sse_event(
                                        "error",
                                        {"message": "Model provider request failed"},
                                    )
                                    yield _sse_event("done", {"status": "failed"})
                                    return

                                logger.info(
                                    "Capability stream upstream_open iteration=%s attempt=%s status_code=%s",
                                    iteration + 1,
                                    attempt + 1,
                                    response.status_code,
                                )

                                line_iter = response.aiter_lines().__aiter__()
                                last_chunk_at = monotonic()
                                heartbeat_count = 0
                                while True:
                                    try:
                                        line = await asyncio.wait_for(
                                            line_iter.__anext__(),
                                            timeout=10.0,
                                        )
                                    except asyncio.TimeoutError:
                                        heartbeat_count += 1
                                        idle_seconds = monotonic() - last_chunk_at
                                        logger.warning(
                                            "Capability stream upstream_idle iteration=%s attempt=%s idle_seconds=%.2f heartbeat_count=%s messages=%s lookup_calls=%s forced_tool_name=%s",
                                            iteration + 1,
                                            attempt + 1,
                                            idle_seconds,
                                            heartbeat_count,
                                            len(messages),
                                            lookup_calls,
                                            forced_tool_name,
                                        )
                                        continue
                                    except StopAsyncIteration:
                                        logger.info(
                                            "Capability stream upstream_closed iteration=%s attempt=%s content_chars=%s tool_call_slots=%s",
                                            iteration + 1,
                                            attempt + 1,
                                            len("".join(attempt_content_parts)),
                                            len(attempt_tool_calls_acc),
                                        )
                                        break

                                    last_chunk_at = monotonic()
                                    if not line or not line.startswith("data: "):
                                        continue

                                    data_str = line[len("data: ") :]
                                    if data_str.strip() == "[DONE]":
                                        logger.info(
                                            "Capability stream upstream_done iteration=%s attempt=%s content_chars=%s tool_call_slots=%s",
                                            iteration + 1,
                                            attempt + 1,
                                            len("".join(attempt_content_parts)),
                                            len(attempt_tool_calls_acc),
                                        )
                                        break

                                    try:
                                        chunk = json.loads(data_str)
                                    except json.JSONDecodeError:
                                        continue

                                    choices = chunk.get("choices") or []
                                    if not choices:
                                        continue

                                    delta = choices[0].get("delta") or {}
                                    if not delta:
                                        continue

                                    if "role" in delta:
                                        attempt_role = delta["role"]

                                    reasoning_piece = _extract_reasoning_fragment(delta)
                                    if reasoning_piece:
                                        yield _sse_event(
                                            "reasoning",
                                            _tag_payload(
                                                {
                                                    "text": reasoning_piece,
                                                    "iteration": iteration + 1,
                                                },
                                                source="parent",
                                            ),
                                        )

                                    text_piece = _extract_content_fragment(delta)
                                    if text_piece:
                                        attempt_content_parts.append(text_piece)

                                    for tc_delta in delta.get("tool_calls") or []:
                                        idx = tc_delta.get("index", 0)
                                        if idx not in attempt_tool_calls_acc:
                                            attempt_tool_calls_acc[idx] = {
                                                "id": "",
                                                "type": "function",
                                                "function": {"name": "", "arguments": ""},
                                            }
                                        entry = attempt_tool_calls_acc[idx]
                                        if tc_delta.get("id"):
                                            entry["id"] += tc_delta["id"]
                                        fn = tc_delta.get("function") or {}
                                        if fn.get("name"):
                                            entry["function"]["name"] += fn["name"]
                                        if fn.get("arguments"):
                                            entry["function"]["arguments"] += fn["arguments"]
                                logger.info(
                                    "Capability stream upstream_exit iteration=%s attempt=%s final_content_chars=%s final_tool_call_slots=%s",
                                    iteration + 1,
                                    attempt + 1,
                                    len("".join(attempt_content_parts)),
                                    len(attempt_tool_calls_acc),
                                )
                            content_parts = attempt_content_parts
                            tool_calls_acc = attempt_tool_calls_acc
                            role = attempt_role
                            logger.info(
                                "Capability stream attempt success iteration=%s content_chars=%s tool_call_slots=%s",
                                iteration + 1,
                                len("".join(content_parts)),
                                len(tool_calls_acc),
                            )
                            stream_success = True
                            break
                        except (
                            httpx.ReadError,
                            httpx.TransportError,
                            httpx.TimeoutException,
                        ):
                            logger.warning(
                                "Capability generation stream transport error attempt=%s/%s iteration=%s",
                                attempt + 1,
                                CAPABILITY_STREAM_RETRIES,
                                iteration + 1,
                            )
                            if attempt < CAPABILITY_STREAM_RETRIES - 1:
                                yield _sse_event(
                                    "status",
                                    _tag_payload(
                                        {"message": "Connection hiccup, retrying stream"},
                                        source="parent",
                                    ),
                                )
                                continue
                            yield _sse_event(
                                "error",
                                {"message": "Upstream stream interrupted. Please retry."},
                            )
                            yield _sse_event("done", {"status": "failed"})
                            return

                    if not stream_success:
                        yield _sse_event(
                            "error",
                            {"message": "Failed to stream model response"},
                        )
                        yield _sse_event("done", {"status": "failed"})
                        return

                    assistant_message: dict[str, Any] = {
                        "role": role,
                        "content": "".join(content_parts) or None,
                    }
                    if tool_calls_acc:
                        assistant_message["tool_calls"] = [
                            tool_calls_acc[i] for i in sorted(tool_calls_acc)
                        ]
                    messages.append(assistant_message)

                    tool_calls = assistant_message.get("tool_calls") or []
                    logger.info(
                            "Capability stream assistant iteration=%s tool_calls=%s content_preview=%s",
                            iteration + 1,
                            len(tool_calls),
                            re.sub(r"\s+", " ", str(assistant_message.get("content") or "").strip())[:260],
                        )
                    _append_debug_trace(
                        trace_id,
                        "capability.assistant_message",
                        {
                            "iteration": iteration + 1,
                            "assistant_message": assistant_message,
                        },
                    )
                    if not tool_calls:
                        content = re.sub(
                            r"\s+",
                            " ",
                            str(assistant_message.get("content") or "").strip(),
                        )[:320]
                        logger.warning(
                            "Capability stream no_tool_calls iteration=%s forced_tool_name=%s content_preview=%s",
                            iteration + 1,
                            forced_tool_name,
                            content,
                        )
                        if forced_tool_name is None:
                            logger.info(
                                "Capability stream returning natural_response iteration=%s content_preview=%s",
                                iteration + 1,
                                content,
                            )
                            _append_debug_trace(
                                trace_id,
                                "capability.final_message",
                                {
                                    "iteration": iteration + 1,
                                    "message": str(assistant_message.get("content") or "").strip(),
                                },
                            )
                            yield _sse_event(
                                "final",
                                _tag_payload(
                                    {
                                        "message": str(
                                            assistant_message.get("content") or ""
                                        ).strip(),
                                        "response_type": "message",
                                    },
                                    source="parent",
                                ),
                            )
                            yield _sse_event("done", {"status": "completed"})
                            return
                        if iteration < CAPABILITY_AGENT_MAX_ITERATIONS - 1:
                            if forced_tool_name == "ai_model_lookup":
                                messages.append(
                                    {
                                        "role": "system",
                                        "content": (
                                            "You still need to call ai_model_lookup. "
                                            "Do not answer directly. "
                                            "Plan the capability fully, then make one consolidated ai_model_lookup call for the unresolved model needs."
                                        ),
                                    }
                                )
                                next_status_message = "Selecting models before finalizing the draft"
                            else:
                                assistant_content = str(
                                    assistant_message.get("content") or ""
                                ).strip()
                                if assistant_content:
                                    try:
                                        rendered_draft = await _render_capability_draft(
                                            assistant_content,
                                            overall_deadline=deadline,
                                            debug_trace_id=trace_id,
                                        )
                                        if valid_lookup_calls < 1:
                                            messages.append(
                                                {
                                                    "role": "system",
                                                    "content": (
                                                        "You attempted to finalize the capability before completing model selection. "
                                                        "Make one consolidated ai_model_lookup call for the full capability, then call render_capability again."
                                                    ),
                                                }
                                            )
                                            forced_tool_name = "ai_model_lookup"
                                            next_status_message = "Selecting models before finalizing the draft"
                                        else:
                                            invalid_model_references = (
                                                await _find_invalid_agent_model_references(
                                                    rendered_draft
                                                )
                                            )
                                            if invalid_model_references:
                                                messages.append(
                                                    {
                                                        "role": "system",
                                                        "content": _invalid_agent_model_instruction(
                                                            invalid_model_references
                                                        ),
                                                    }
                                                )
                                                forced_tool_name = None
                                                next_status_message = (
                                                    "Rechecking selected models"
                                                )
                                            else:
                                                yield _sse_event(
                                                    "final",
                                                    _tag_payload(
                                                        {
                                                            "draft": rendered_draft.model_dump(
                                                                mode="json"
                                                            )
                                                        },
                                                        source="parent",
                                                    ),
                                                )
                                                _append_debug_trace(
                                                    trace_id,
                                                    "capability.final_draft_from_forced_render_fallback",
                                                    {
                                                        "iteration": iteration + 1,
                                                        "draft": rendered_draft.model_dump(
                                                            mode="json"
                                                        ),
                                                    },
                                                )
                                                yield _sse_event(
                                                    "done", {"status": "completed"}
                                                )
                                                return
                                    except Exception:
                                        messages.append(
                                            {
                                                "role": "system",
                                                "content": (
                                                    "Do not answer directly. "
                                                    "When planning is complete, call render_capability with one rough JSON object "
                                                    "for the full capability draft. "
                                                    "If model selection is still unresolved, call ai_model_lookup first."
                                                ),
                                            }
                                        )
                                        forced_tool_name = "render_capability"
                                        next_status_message = "Rendering the capability draft"
                                else:
                                    messages.append(
                                        {
                                            "role": "system",
                                            "content": (
                                                "Do not answer directly. "
                                                "When planning is complete, call render_capability with one rough JSON object "
                                                "for the full capability draft. "
                                                "If model selection is still unresolved, call ai_model_lookup first."
                                            ),
                                        }
                                    )
                                    forced_tool_name = "render_capability"
                                    next_status_message = "Rendering the capability draft"
                            yield _sse_event(
                                "status",
                                _tag_payload(
                                    {"message": next_status_message},
                                    source="parent",
                                ),
                            )
                            continue

                        yield _sse_event(
                            "error",
                            {"message": "Model did not call render_capability before finishing"},
                        )
                        yield _sse_event("done", {"status": "failed"})
                        return

                    rendered_draft: CapabilityGenerationResponse | None = None
                    iteration_reasons: list[str] = []
                    iteration_tool_names: list[str] = []
                    iteration_tool_errors: list[str] = []
                    for tool_call in tool_calls:
                        function_info = tool_call.get("function") or {}
                        tool_name = function_info.get("name")
                        if tool_name not in {"ai_model_lookup", "render_capability"}:
                            logger.warning(
                                "Capability stream unsupported tool iteration=%s tool=%s",
                                iteration + 1,
                                tool_name,
                            )
                            continue

                        try:
                            fn_args = json.loads(function_info.get("arguments", "{}"))
                        except json.JSONDecodeError:
                            fn_args = {}

                        if tool_name == "ai_model_lookup":
                            question = str(fn_args.get("question") or "").strip()
                            caption = _tool_caption_from_lookup_question(question)
                            normalized_question = re.sub(r"\s+", " ", question).strip()
                            lookup_question_counts[normalized_question] = (
                                lookup_question_counts.get(normalized_question, 0) + 1
                            )
                            logger.info(
                                "Capability stream lookup_request iteration=%s repeat_count=%s question=%s",
                                iteration + 1,
                                lookup_question_counts[normalized_question],
                                normalized_question[:320],
                            )
                            if lookup_question_counts[normalized_question] > 1:
                                logger.warning(
                                    "Capability stream repeated_lookup_question iteration=%s repeat_count=%s question=%s",
                                    iteration + 1,
                                    lookup_question_counts[normalized_question],
                                    normalized_question[:320],
                                )
                        else:
                            question = ""
                            caption = _render_capability_tool_caption()
                            rough_json_preview = re.sub(
                                r"\s+",
                                " ",
                                str(fn_args.get("rough_json") or fn_args.get("capability_config") or ""),
                            )[:320]
                            logger.info(
                                "Capability stream render_request iteration=%s rough_json_preview=%s",
                                iteration + 1,
                                rough_json_preview,
                            )
                        logger.info(
                            "Capability stream parent_tool_start iteration=%s tool=%s caption=%s question=%s",
                            iteration + 1,
                            tool_name,
                            caption,
                            re.sub(r"\s+", " ", question)[:260],
                        )
                        _append_debug_trace(
                            trace_id,
                            "capability.parent_tool_start",
                            {
                                "iteration": iteration + 1,
                                "tool_name": tool_name,
                                "caption": caption,
                                "fn_args": fn_args,
                            },
                        )
                        yield _sse_event(
                            "tool_start",
                            _tag_payload(
                                {
                                    "tool": tool_name,
                                    "caption": caption,
                                    "iteration": iteration + 1,
                                },
                                source="parent",
                            ),
                        )

                        if tool_name == "ai_model_lookup" and not question:
                            result: dict[str, Any] = {"error": "question is required"}
                        elif tool_name == "render_capability":
                            rough_json = str(fn_args.get("rough_json") or "").strip()
                            if not rough_json:
                                raw_config = fn_args.get("capability_config")
                                if raw_config is not None:
                                    rough_json = json.dumps(raw_config)
                            try:
                                candidate_draft = await _render_capability_draft(
                                    rough_json,
                                    overall_deadline=deadline,
                                    debug_trace_id=trace_id,
                                )
                                invalid_model_references = (
                                    await _find_invalid_agent_model_references(
                                        candidate_draft
                                    )
                                )
                                if invalid_model_references:
                                    invalid_model_ids = sorted(
                                        {
                                            reference.llm_model
                                            for reference in invalid_model_references
                                            if reference.llm_model
                                        }
                                    )
                                    rendered_draft = None
                                    result = {
                                        "error": (
                                            "capability draft referenced llm_model values "
                                            "not found in ai-models-filtered.id"
                                        ),
                                        "invalid_model_ids": invalid_model_ids,
                                        "invalid_agents": [
                                            reference.model_dump(mode="json")
                                            for reference in invalid_model_references
                                        ],
                                        "render_model": CAPABILITY_RENDER_MODEL,
                                    }
                                    logger.warning(
                                        "Capability stream render_invalid_agent_models iteration=%s invalid_model_ids=%s invalid_agents=%s",
                                        iteration + 1,
                                        invalid_model_ids,
                                        [
                                            reference.model_dump(mode="json")
                                            for reference in invalid_model_references
                                        ],
                                    )
                                else:
                                    rendered_draft = candidate_draft
                                    forced_tool_name = None
                                    result = {
                                        "draft": rendered_draft.model_dump(mode="json"),
                                        "render_model": CAPABILITY_RENDER_MODEL,
                                    }
                                    logger.info(
                                        "Capability stream render_tool_result iteration=%s title=%s agents=%s",
                                        iteration + 1,
                                        rendered_draft.title,
                                        len(rendered_draft.agents),
                                    )
                            except Exception as exc:
                                logger.exception("render_capability tool failed")
                                sentry_sdk.capture_exception(exc)
                                result = {"error": "capability render failed"}
                        else:
                            child_event_queue: asyncio.Queue[
                                tuple[str, dict[str, Any]]
                            ] = asyncio.Queue()

                            async def emit_child_event(
                                event: str, payload: dict[str, Any]
                            ):
                                await child_event_queue.put((event, payload))

                            try:
                                lookup_task = asyncio.create_task(
                                    _lookup_ai_model(
                                        question,
                                        event_callback=emit_child_event,
                                        overall_deadline=deadline,
                                        debug_trace_id=trace_id,
                                    )
                                )
                                while True:
                                    if datetime.now(timezone.utc) >= deadline:
                                        lookup_task.cancel()
                                        logger.warning(
                                            "Capability stream overall timeout while waiting for child lookup prompt=%s iteration=%s",
                                            re.sub(r"\s+", " ", prompt).strip()[:220],
                                            iteration + 1,
                                        )
                                        yield _sse_event(
                                            "error",
                                            {
                                                "message": (
                                                    f"Capability generation exceeded {CAPABILITY_TOTAL_TIMEOUT_SECONDS} seconds"
                                                )
                                            },
                                        )
                                        yield _sse_event("done", {"status": "failed"})
                                        return

                                    if lookup_task.done() and child_event_queue.empty():
                                        break

                                    try:
                                        child_event, child_payload = await asyncio.wait_for(
                                            child_event_queue.get(),
                                            timeout=0.05,
                                        )
                                    except asyncio.TimeoutError:
                                        continue

                                    logger.info(
                                        "Capability stream forwarding child_event iteration=%s event=%s tool=%s status=%s",
                                        iteration + 1,
                                        child_event,
                                        child_payload.get("tool"),
                                        child_payload.get("status"),
                                    )
                                    _append_debug_trace(
                                        trace_id,
                                        "capability.child_event",
                                        {
                                            "iteration": iteration + 1,
                                            "event": child_event,
                                            "payload": child_payload,
                                        },
                                    )

                                    yield _sse_event(
                                        child_event,
                                        _tag_payload(
                                            child_payload,
                                            source="child",
                                            parent_tool="ai_model_lookup",
                                            child_agent="model_selection",
                                        ),
                                    )

                                result = await lookup_task
                                lookup_calls += 1
                                forced_tool_name = None
                                valid_lookup_calls += 1
                                suspicious_model, suspicious_reason = _is_suspicious_model_id(
                                    result.get("primary_model")
                                )
                                logger.info(
                                    "Capability stream parent_tool_result iteration=%s primary_model=%s suspicious=%s suspicious_reason=%s recommendation_preview=%s",
                                    iteration + 1,
                                    result.get("primary_model"),
                                    suspicious_model,
                                    suspicious_reason,
                                    re.sub(
                                        r"\s+",
                                        " ",
                                        str(result.get("recommendation") or ""),
                                    )[:260],
                                )
                                if suspicious_model:
                                    logger.warning(
                                        "Capability stream suspicious_model_lookup_result iteration=%s question=%s primary_model=%s backup_model=%s reason=%s recommendation=%s",
                                        iteration + 1,
                                        re.sub(r"\s+", " ", question)[:260],
                                        result.get("primary_model"),
                                        result.get("backup_model"),
                                        suspicious_reason,
                                        re.sub(
                                            r"\s+",
                                            " ",
                                            str(result.get("recommendation") or ""),
                                        )[:520],
                                    )
                            except Exception as exc:
                                logger.exception("ai_model_lookup tool failed")
                                sentry_sdk.capture_exception(exc)
                                _append_debug_trace(
                                    trace_id,
                                    "capability.lookup_exception",
                                    {
                                        "iteration": iteration + 1,
                                        "question": question,
                                        "error": str(exc),
                                    },
                                )
                                result = {"error": "model lookup failed"}

                        iteration_tool_names.append(str(tool_name))
                        if "error" in result:
                            iteration_tool_errors.append(str(tool_name))
                            iteration_reasons.append(f"{tool_name}_error")
                            if iteration < CAPABILITY_AGENT_MAX_ITERATIONS - 1:
                                if tool_name == "render_capability":
                                    if result.get("invalid_agents"):
                                        messages.append(
                                            {
                                                "role": "system",
                                                "content": _invalid_agent_model_instruction(
                                                    [
                                                        InvalidAgentModelReference.model_validate(
                                                            reference
                                                        )
                                                        for reference in result.get(
                                                            "invalid_agents", []
                                                        )
                                                    ]
                                                ),
                                            }
                                        )
                                        forced_tool_name = None
                                        iteration_reasons.append(
                                            "render_invalid_agent_models"
                                        )
                                    else:
                                        messages.append(
                                            {
                                                "role": "system",
                                                "content": (
                                                    "The render_capability tool failed. "
                                                    "Call render_capability again with a single rough JSON object for the full capability draft."
                                                ),
                                            }
                                        )
                                        forced_tool_name = "render_capability"
                                    logger.info(
                                        "Capability stream injected_followup_instruction iteration=%s reason=render_tool_error next_forced_tool=%s",
                                        iteration + 1,
                                        forced_tool_name,
                                    )
                                    _append_debug_trace(
                                        trace_id,
                                        "capability.injected_followup_instruction",
                                        {
                                            "iteration": iteration + 1,
                                            "reason": "render_tool_error",
                                            "forced_tool_name": forced_tool_name,
                                            "content": messages[-1]["content"],
                                        },
                                    )
                                elif tool_name == "ai_model_lookup":
                                    messages.append(
                                        {
                                            "role": "system",
                                            "content": (
                                                "The previous ai_model_lookup result was invalid. "
                                                "Do not repeat the same lookup with minor wording changes. "
                                                "Plan all remaining agents first, then call ai_model_lookup once with one consolidated question covering all remaining model needs, shared-model opportunities, modalities, and tradeoffs. "
                                                "Use only real model identifiers in llm_model fields, never tool names, function names, placeholders, or analysis notes."
                                            ),
                                        }
                                    )
                                    forced_tool_name = "ai_model_lookup"
                                    logger.info(
                                        "Capability stream injected_followup_instruction iteration=%s reason=lookup_tool_error next_forced_tool=%s",
                                        iteration + 1,
                                        forced_tool_name,
                                    )
                                    _append_debug_trace(
                                        trace_id,
                                        "capability.injected_followup_instruction",
                                        {
                                            "iteration": iteration + 1,
                                            "reason": "lookup_tool_error",
                                            "forced_tool_name": forced_tool_name,
                                            "content": messages[-1]["content"],
                                        },
                                    )
                            logger.warning(
                                "Capability stream parent_tool_error iteration=%s tool=%s caption=%s error=%s",
                                iteration + 1,
                                tool_name,
                                caption,
                                result.get("error"),
                            )
                            yield _sse_event(
                                "tool_result",
                                _tag_payload(
                                    {
                                        "tool": tool_name,
                                        "caption": caption,
                                        "status": "error",
                                        "error": result.get("error"),
                                        **(
                                            {
                                                "invalid_model_ids": result.get(
                                                    "invalid_model_ids"
                                                )
                                            }
                                            if result.get("invalid_model_ids")
                                            else {}
                                        ),
                                    },
                                    source="parent",
                                ),
                            )
                        else:
                            logger.info(
                                "Capability stream parent_tool_ok iteration=%s tool=%s caption=%s primary_model=%s",
                                iteration + 1,
                                tool_name,
                                caption,
                                result.get("primary_model"),
                            )
                            if tool_name == "ai_model_lookup":
                                suspicious_model, suspicious_reason = _is_suspicious_model_id(
                                    result.get("primary_model")
                                )
                                if suspicious_model:
                                    iteration_reasons.append(
                                        f"suspicious_model_lookup:{suspicious_reason}"
                                    )
                            yield _sse_event(
                                "tool_result",
                                _tag_payload(
                                    {
                                        "tool": tool_name,
                                        "caption": caption,
                                        "status": "ok",
                                        **(
                                            {"primary_model": result.get("primary_model")}
                                            if result.get("primary_model")
                                            else {}
                                        ),
                                        **(
                                            {"draft": result.get("draft")}
                                            if result.get("draft")
                                            else {}
                                        ),
                                        **(
                                            {"render_model": result.get("render_model")}
                                            if result.get("render_model")
                                            else {}
                                        ),
                                    },
                                    source="parent",
                                ),
                            )

                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tool_call.get("id"),
                                "content": json.dumps(result),
                            }
                        )
                        logger.info(
                            "Capability stream parent_tool_message_appended iteration=%s tool_call_id=%s status=%s total_messages=%s",
                            iteration + 1,
                            tool_call.get("id"),
                            "error" if "error" in result else "ok",
                            len(messages),
                        )
                        _append_debug_trace(
                            trace_id,
                            "capability.parent_tool_result",
                            {
                                "iteration": iteration + 1,
                                "tool_name": tool_name,
                                "result": result,
                            },
                        )

                    if rendered_draft is not None:
                        if valid_lookup_calls < 1:
                            if iteration < CAPABILITY_AGENT_MAX_ITERATIONS - 1:
                                messages.append(
                                    {
                                        "role": "system",
                                        "content": (
                                            "You called render_capability before finishing model selection. "
                                            "Make one consolidated ai_model_lookup call for the capability, then call render_capability again with the updated rough JSON."
                                        ),
                                    }
                                )
                                forced_tool_name = "ai_model_lookup"
                                logger.warning(
                                    "Capability stream rendered draft before valid model lookup iteration=%s agents=%s valid_lookup_calls=%s",
                                    iteration + 1,
                                    len(rendered_draft.agents),
                                    valid_lookup_calls,
                                )
                                logger.info(
                                    "Capability stream injected_followup_instruction iteration=%s reason=rendered_before_enough_lookups next_forced_tool=%s",
                                    iteration + 1,
                                    forced_tool_name,
                                )
                                _append_debug_trace(
                                    trace_id,
                                    "capability.injected_followup_instruction",
                                    {
                                        "iteration": iteration + 1,
                                        "reason": "rendered_before_enough_lookups",
                                        "forced_tool_name": forced_tool_name,
                                        "content": messages[-1]["content"],
                                    },
                                )
                                yield _sse_event(
                                    "status",
                                    _tag_payload(
                                        {
                                            "message": "Selecting models before finalizing the draft"
                                        },
                                        source="parent",
                                    ),
                                )
                                continue

                            yield _sse_event(
                                "error",
                                {
                                    "message": (
                                        "Model returned a rendered draft without a valid ai_model_lookup result"
                                    )
                                },
                            )
                            yield _sse_event("done", {"status": "failed"})
                            return

                        forced_tool_name = None
                        yield _sse_event(
                            "final",
                            _tag_payload(
                                {"draft": rendered_draft.model_dump(mode="json")},
                                source="parent",
                            ),
                        )
                        _append_debug_trace(
                            trace_id,
                            "capability.final_draft",
                            {
                                "iteration": iteration + 1,
                                "draft": rendered_draft.model_dump(mode="json"),
                            },
                        )
                        yield _sse_event("done", {"status": "completed"})
                        return

                    if not rendered_draft and "render_capability" not in iteration_tool_names:
                        iteration_reasons.append("no_render_capability_tool_call")
                    if (
                        "ai_model_lookup" in iteration_tool_names
                        and "render_capability" not in iteration_tool_names
                    ):
                        iteration_reasons.append("lookup_without_render_followup")
                        if (
                            not iteration_tool_errors
                            and forced_tool_name is None
                            and iteration < CAPABILITY_AGENT_MAX_ITERATIONS - 1
                        ):
                            messages.append(
                                {
                                    "role": "system",
                                    "content": (
                                        "You already have model lookup information. "
                                        "Do not call ai_model_lookup again unless there is a clearly different unresolved model need. "
                                        "Now call render_capability with one complete rough JSON object for the full capability draft."
                                    ),
                                }
                            )
                            forced_tool_name = "render_capability"
                            iteration_reasons.append(
                                "forced_render_after_successful_lookup"
                            )
                            logger.info(
                                "Capability stream injected_followup_instruction iteration=%s reason=lookup_without_render next_forced_tool=%s",
                                iteration + 1,
                                forced_tool_name,
                            )
                            _append_debug_trace(
                                trace_id,
                                "capability.injected_followup_instruction",
                                {
                                    "iteration": iteration + 1,
                                    "reason": "lookup_without_render",
                                    "forced_tool_name": forced_tool_name,
                                    "content": messages[-1]["content"],
                                },
                            )

                    logger.info(
                        "Capability stream tool_round_complete iteration=%s total_messages=%s next_step=continuing_planning forced_tool_name=%s tools=%s tool_errors=%s reasons=%s",
                        iteration + 1,
                        len(messages),
                        forced_tool_name,
                        iteration_tool_names,
                        iteration_tool_errors,
                        iteration_reasons,
                    )
                    _append_debug_trace(
                        trace_id,
                        "capability.iteration_summary",
                        {
                            "iteration": iteration + 1,
                            "forced_tool_name": forced_tool_name,
                            "iteration_tool_names": iteration_tool_names,
                            "iteration_tool_errors": iteration_tool_errors,
                            "iteration_reasons": iteration_reasons,
                            "lookup_calls": lookup_calls,
                            "total_messages": len(messages),
                        },
                    )
                    yield _sse_event(
                        "status",
                        _tag_payload(
                            {"message": "Continuing capability planning"},
                            source="parent",
                        ),
                    )
                    logger.info(
                        "Capability stream parent_status_emitted iteration=%s message=%s total_messages=%s",
                        iteration + 1,
                        "Continuing capability planning",
                        len(messages),
                    )

                yield _sse_event(
                    "error",
                    {"message": "Max iterations reached without a final answer"},
                )
                logger.warning(
                    "Capability stream max iterations reached prompt=%s total_messages=%s lookup_calls=%s repeated_lookup_questions=%s",
                    re.sub(r"\s+", " ", prompt).strip()[:220],
                    len(messages),
                    lookup_calls,
                    {
                        key[:120]: count
                        for key, count in lookup_question_counts.items()
                        if count > 1
                    },
                )
                _append_debug_trace(
                    trace_id,
                    "capability.max_iterations",
                    {
                        "prompt": prompt,
                        "total_messages": len(messages),
                        "lookup_calls": lookup_calls,
                        "repeated_lookup_questions": {
                            key: count
                            for key, count in lookup_question_counts.items()
                            if count > 1
                        },
                    },
                )
                yield _sse_event("done", {"status": "failed"})
        except Exception:
            logger.exception("Unhandled exception in capability generation stream")
            _append_debug_trace(
                trace_id,
                "capability.unhandled_exception",
                {"error": "Unexpected server error during streaming"},
            )
            yield _sse_event(
                "error",
                {"message": "Unexpected server error during streaming"},
            )
            yield _sse_event("done", {"status": "failed"})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


async def _get_or_create_category(
    *,
    brand_id: str,
    created_by: str,
    title: str,
    category_type: CapabilityCategoryType,
) -> SavedCategoryReference:
    normalized_title = _normalize_title(title)
    normalized_key = _normalize_taxonomy_key(normalized_title)
    existing = await db.capability_category.find_one(
        {
            "brand_id": brand_id,
            "type": category_type,
            "normalized_title": normalized_key,
        }
    )
    if not existing:
        existing = await db.capability_category.find_one(
            {
                "brand_id": brand_id,
                "type": category_type,
                **_case_insensitive_exact("title", normalized_title),
            }
        )
        if existing and existing.get("normalized_title") != normalized_key:
            await db._update_one(
                db.capability_category,
                {"_id": existing["_id"]},
                {"$set": {"normalized_title": normalized_key}},
            )
    if existing:
        return SavedCategoryReference(
            id=str(existing["_id"]),
            title=existing["title"],
            type=category_type,
            reused=True,
        )

    now = datetime.now(timezone.utc)
    category = CapabilityCategory(
        brand_id=brand_id,
        created_by=created_by,
        created_at=now,
        updated_at=now,
        type=category_type,
        title=normalized_title,
        normalized_title=normalized_key,
    )
    try:
        result = await db._insert_one(
            db.capability_category,
            category.model_dump(mode="python"),
        )
    except Exception:
        existing = await db.capability_category.find_one(
            {
                "brand_id": brand_id,
                "type": category_type,
                "normalized_title": normalized_key,
            }
        )
        if not existing:
            raise
        return SavedCategoryReference(
            id=str(existing["_id"]),
            title=existing["title"],
            type=category_type,
            reused=True,
        )
    return SavedCategoryReference(
        id=str(result.inserted_id),
        title=category.title,
        type=category.type,
        reused=False,
    )


async def _get_or_create_subcategory(
    *,
    brand_id: str,
    created_by: str,
    title: str,
    category_id: str,
) -> SavedSubcategoryReference:
    normalized_title = _normalize_title(title)
    normalized_key = _normalize_taxonomy_key(normalized_title)
    existing = await db.capability_subcategory.find_one(
        {
            "brand_id": brand_id,
            "category_id": category_id,
            "normalized_title": normalized_key,
        }
    )
    if not existing:
        existing = await db.capability_subcategory.find_one(
            {
                "brand_id": brand_id,
                "category_id": category_id,
                **_case_insensitive_exact("title", normalized_title),
            }
        )
        if existing and existing.get("normalized_title") != normalized_key:
            await db._update_one(
                db.capability_subcategory,
                {"_id": existing["_id"]},
                {"$set": {"normalized_title": normalized_key}},
            )
    if existing:
        return SavedSubcategoryReference(
            id=str(existing["_id"]),
            title=existing["title"],
            category_id=existing["category_id"],
            reused=True,
        )

    now = datetime.now(timezone.utc)
    subcategory = CapabilitySubcategory(
        brand_id=brand_id,
        created_by=created_by,
        created_at=now,
        updated_at=now,
        category_id=category_id,
        title=normalized_title,
        normalized_title=normalized_key,
    )
    try:
        result = await db._insert_one(
            db.capability_subcategory,
            subcategory.model_dump(mode="python"),
        )
    except Exception:
        existing = await db.capability_subcategory.find_one(
            {
                "brand_id": brand_id,
                "category_id": category_id,
                "normalized_title": normalized_key,
            }
        )
        if not existing:
            raise
        return SavedSubcategoryReference(
            id=str(existing["_id"]),
            title=existing["title"],
            category_id=existing["category_id"],
            reused=True,
        )
    return SavedSubcategoryReference(
        id=str(result.inserted_id),
        title=subcategory.title,
        category_id=subcategory.category_id,
        reused=False,
    )


async def _create_agents(
    *,
    brand_id: str,
    created_by: str,
    draft: CapabilityGenerationResponse,
) -> list[SavedAgentReference]:
    now = datetime.now(timezone.utc)
    saved_agents: list[SavedAgentReference] = []
    for generated_agent in draft.agents:
        agent = Agent(
            brand_id=brand_id,
            created_by=created_by,
            created_at=now,
            updated_at=now,
            **generated_agent.model_dump(mode="python"),
        )
        result = await db._insert_one(db.agent, agent.model_dump(mode="python"))
        saved_agents.append(
            SavedAgentReference(id=str(result.inserted_id), name=agent.name)
        )
    return saved_agents


async def _create_capability(
    *,
    brand_id: str,
    created_by: str,
    draft: CapabilityGenerationResponse,
    task_category_id: str,
    task_subcategory_id: str,
    goal_category_id: str,
    goal_subcategory_id: str,
    agent_ids: list[str],
) -> str:
    now = datetime.now(timezone.utc)
    capability = Capability(
        brand_id=brand_id,
        created_by=created_by,
        created_at=now,
        updated_at=now,
        title=draft.title,
        description=draft.description,
        task_category_id=task_category_id,
        task_subcategory_id=task_subcategory_id,
        goal_category_id=goal_category_id,
        goal_subcategory_id=goal_subcategory_id,
        agent_orchestration_prompt=draft.agent_orchestration_prompt,
        is_published=False,
        is_cloned=False,
        likes=0,
        protected_last_months=0,
        protected_last_months_trend=[],
        domains=0,
        followings=0,
        agent_names=[agent.name for agent in draft.agents],
        collab_community_names=[],
        knowledge_contributor_names=[],
        preview_assets=[],
        agent_ids=agent_ids,
        contributing_user_ids=[],
        contributing_community_ids=[],
    )
    result = await db._insert_one(db.capability, capability.model_dump(mode="python"))
    return str(result.inserted_id)


def _to_non_negative_int(value: Any, default: int = 0) -> int:
    try:
        parsed = int(value)
        return parsed if parsed >= 0 else default
    except (TypeError, ValueError):
        return default


def _normalize_label_list(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []

    normalized: list[str] = []
    for value in values:
        text = str(value or "").strip()
        if text:
            normalized.append(text)
    return normalized


def _dedupe_preserve_order(values: list[str]) -> list[str]:
    seen: set[str] = set()
    deduped: list[str] = []
    for value in values:
        normalized = str(value or "").strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        deduped.append(normalized)
    return deduped


async def _resolve_agent_names(agent_ids: list[str]) -> list[str]:
    if getattr(db, "db", None) is None or not hasattr(db, "agent"):
        return []

    names: list[str] = []
    for agent_id in agent_ids:
        identifier = str(agent_id or "").strip()
        if not identifier:
            continue
        agent_doc = await db.agent.find_one({"_id": identifier})
        if not agent_doc:
            continue
        name = str(agent_doc.get("name") or "").strip()
        if name:
            names.append(name)
    return names


def _entities_from_ids_and_names(ids: list[str], names: list[str]) -> list[CapabilityEditEntity]:
    entities: list[CapabilityEditEntity] = []
    for index, identifier in enumerate(ids):
        normalized_id = str(identifier or "").strip()
        if not normalized_id:
            continue
        name = names[index] if index < len(names) else normalized_id
        normalized_name = str(name or "").strip() or normalized_id
        entities.append(
            CapabilityEditEntity(
                id=normalized_id,
                name=normalized_name,
            )
        )
    return entities


async def _selected_agent_entities(doc: dict[str, Any]) -> list[CapabilityEditEntity]:
    agent_ids = _dedupe_preserve_order(
        [str(value).strip() for value in (doc.get("agent_ids") or [])]
    )
    if not agent_ids:
        return []

    selected: list[CapabilityEditEntity] = []
    existing_names = _normalize_label_list(doc.get("agent_names"))
    for index, agent_id in enumerate(agent_ids):
        resolved_name = existing_names[index] if index < len(existing_names) else ""
        if not resolved_name:
            agent_doc = await db.agent.find_one({"_id": agent_id}) if hasattr(db, "agent") else None
            resolved_name = str((agent_doc or {}).get("name") or "").strip()
        selected.append(
            CapabilityEditEntity(
                id=agent_id,
                name=resolved_name or agent_id,
            )
        )
    return selected


def _selected_named_entities(
    ids: Any,
    names: Any,
) -> list[CapabilityEditEntity]:
    normalized_ids = _dedupe_preserve_order([str(value).strip() for value in (ids or [])])
    normalized_names = _normalize_label_list(names)
    if normalized_ids:
        return _entities_from_ids_and_names(normalized_ids, normalized_names)

    return [
        CapabilityEditEntity(id=name, name=name)
        for name in _dedupe_preserve_order(normalized_names)
    ]


async def _build_capability_edit_suggestions(
    *,
    capability_doc: dict[str, Any],
    selected_agents: list[CapabilityEditEntity],
    selected_communities: list[CapabilityEditEntity],
    selected_contributors: list[CapabilityEditEntity],
) -> CapabilityEditSuggestions:
    owner = str(capability_doc.get("brand_id") or "").strip()
    selected_agent_ids = {item.id for item in selected_agents}
    selected_community_ids = {item.id for item in selected_communities}
    selected_contributor_ids = {item.id for item in selected_contributors}

    agent_suggestions: list[CapabilityEditEntity] = []
    if owner and hasattr(db, "agent"):
        docs = await db.agent.find({"brand_id": owner}, {"_id": 1, "name": 1}).to_list(length=10000)
        for agent_doc in docs:
            agent_id = str(agent_doc.get("_id") or "").strip()
            if not agent_id or agent_id in selected_agent_ids:
                continue
            agent_name = str(agent_doc.get("name") or "").strip() or agent_id
            agent_suggestions.append(CapabilityEditEntity(id=agent_id, name=agent_name))

    community_name_by_id: dict[str, str] = {}
    contributor_name_by_id: dict[str, str] = {}
    if owner and hasattr(db, "capability"):
        docs = await db.capability.find(
            {"brand_id": owner},
            {
                "_id": 0,
                "contributing_community_ids": 1,
                "collab_community_names": 1,
                "contributing_user_ids": 1,
                "knowledge_contributor_names": 1,
            },
        ).to_list(length=10000)
        for item in docs:
            community_entities = _selected_named_entities(
                item.get("contributing_community_ids"),
                item.get("collab_community_names"),
            )
            for entity in community_entities:
                community_name_by_id.setdefault(entity.id, entity.name)

            contributor_entities = _selected_named_entities(
                item.get("contributing_user_ids"),
                item.get("knowledge_contributor_names"),
            )
            for entity in contributor_entities:
                contributor_name_by_id.setdefault(entity.id, entity.name)

    community_suggestions = [
        CapabilityEditEntity(id=entity_id, name=name)
        for entity_id, name in community_name_by_id.items()
        if entity_id not in selected_community_ids
    ]
    contributor_suggestions = [
        CapabilityEditEntity(id=entity_id, name=name)
        for entity_id, name in contributor_name_by_id.items()
        if entity_id not in selected_contributor_ids
    ]

    return CapabilityEditSuggestions(
        agents=agent_suggestions,
        collab_communities=community_suggestions,
        knowledge_contributors=contributor_suggestions,
    )


async def _build_capability_edit_page_payload(
    capability_doc: dict[str, Any],
) -> CapabilityEditPageResponse:
    selected_agents = await _selected_agent_entities(capability_doc)
    selected_communities = _selected_named_entities(
        capability_doc.get("contributing_community_ids"),
        capability_doc.get("collab_community_names"),
    )
    selected_contributors = _selected_named_entities(
        capability_doc.get("contributing_user_ids"),
        capability_doc.get("knowledge_contributor_names"),
    )
    suggestions = await _build_capability_edit_suggestions(
        capability_doc=capability_doc,
        selected_agents=selected_agents,
        selected_communities=selected_communities,
        selected_contributors=selected_contributors,
    )

    return CapabilityEditPageResponse(
        capability=CapabilityEditPageData(
            id=str(capability_doc.get("_id") or "").strip(),
            title=str(capability_doc.get("title") or "").strip() or "Untitled Capability",
            description=str(capability_doc.get("description") or "").strip(),
            owner=str(capability_doc.get("brand_id") or "").strip(),
            likes=_to_non_negative_int(capability_doc.get("likes"), default=0),
            followings=_to_non_negative_int(capability_doc.get("followings"), default=0),
            domains=_to_non_negative_int(capability_doc.get("domains"), default=0),
            protected_last_months=_to_non_negative_int(
                capability_doc.get("protected_last_months"),
                default=0,
            ),
            is_published=bool(capability_doc.get("is_published", False)),
            is_cloned=bool(capability_doc.get("is_cloned", False)),
            preview_assets=[
                {
                    "media_url": str(asset.get("media_url") or "").strip(),
                    "mime_type": str(asset.get("mime_type") or "").strip(),
                    "order": _to_non_negative_int(asset.get("order"), default=0),
                }
                for asset in (capability_doc.get("preview_assets") or [])
            ],
            agents=selected_agents,
            collab_communities=selected_communities,
            knowledge_contributors=selected_contributors,
        ),
        suggestions=suggestions,
    )


async def _capability_summary_from_doc(doc: dict[str, Any]) -> CapabilityListItem:
    agent_ids = [str(value).strip() for value in (doc.get("agent_ids") or []) if str(value).strip()]
    agent_names = _normalize_label_list(doc.get("agent_names"))
    if not agent_names and agent_ids:
        agent_names = await _resolve_agent_names(agent_ids)

    return CapabilityListItem(
        id=str(doc.get("_id") or ""),
        title=str(doc.get("title") or "").strip() or "Untitled Capability",
        description=str(doc.get("description") or "").strip(),
        owner=str(doc.get("brand_id") or "").strip(),
        is_published=bool(doc.get("is_published", False)),
        is_cloned=bool(doc.get("is_cloned", False)),
        likes=_to_non_negative_int(doc.get("likes"), default=0),
        protected_last_months=_to_non_negative_int(
            doc.get("protected_last_months"),
            default=0,
        ),
        protected_last_months_trend=[
            _to_non_negative_int(point, default=0)
            for point in (doc.get("protected_last_months_trend") or [])
        ],
        domains=_to_non_negative_int(doc.get("domains"), default=0),
        followings=_to_non_negative_int(doc.get("followings"), default=0),
        agent_names=agent_names,
        collab_community_names=_normalize_label_list(
            doc.get("collab_community_names")
        ) or [
            str(value).strip()
            for value in (doc.get("contributing_community_ids") or [])
            if str(value).strip()
        ],
        knowledge_contributor_names=_normalize_label_list(
            doc.get("knowledge_contributor_names")
        ) or [
            str(value).strip()
            for value in (doc.get("contributing_user_ids") or [])
            if str(value).strip()
        ],
        task_category_id=str(doc.get("task_category_id") or "").strip(),
        task_subcategory_id=str(doc.get("task_subcategory_id") or "").strip(),
        goal_category_id=str(doc.get("goal_category_id") or "").strip(),
        goal_subcategory_id=str(doc.get("goal_subcategory_id") or "").strip(),
        agents=len(agent_ids),
        collab_communities=len(doc.get("contributing_community_ids") or []),
        knowledge_contributors=len(doc.get("contributing_user_ids") or []),
        is_added=False,
    )


def _octo_category_reference_from_doc(
    doc: dict[str, Any] | None,
) -> CapabilityCategoryReference | None:
    if not doc:
        return None

    identifier = str(doc.get("_id") or "").strip()
    title = str(doc.get("title") or "").strip()
    category_type = doc.get("type")
    if not identifier or not title or category_type is None:
        return None

    return CapabilityCategoryReference(
        id=identifier,
        title=title,
        type=category_type,
    )


def _octo_subcategory_reference_from_doc(
    doc: dict[str, Any] | None,
) -> CapabilitySubcategoryReference | None:
    if not doc:
        return None

    identifier = str(doc.get("_id") or "").strip()
    title = str(doc.get("title") or "").strip()
    if not identifier or not title:
        return None

    return CapabilitySubcategoryReference(
        id=identifier,
        title=title,
    )


def _octo_named_references(
    *,
    ids: Any,
    names: Any,
) -> list[CapabilityNamedReference]:
    normalized_ids = _dedupe_preserve_order(
        [str(value).strip() for value in (ids or [])]
    )
    normalized_names = _normalize_label_list(names)
    if normalized_ids:
        references: list[CapabilityNamedReference] = []
        for index, identifier in enumerate(normalized_ids):
            fallback_name = normalized_names[index] if index < len(normalized_names) else identifier
            references.append(
                CapabilityNamedReference(
                    id=identifier,
                    name=str(fallback_name or "").strip() or identifier,
                )
            )
        return references

    return [
        CapabilityNamedReference(id=name, name=name)
        for name in _dedupe_preserve_order(normalized_names)
    ]


def _json_safe_model_payload(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            str(key): _json_safe_model_payload(item)
            for key, item in value.items()
            if "_id" not in str(key)
            and str(key) != "endpoints"
            and str(key) != "top_apps"
        }
    if isinstance(value, list):
        return [_json_safe_model_payload(item) for item in value]
    if isinstance(value, tuple):
        return [_json_safe_model_payload(item) for item in value]
    if isinstance(value, (datetime,)):
        return value.isoformat()
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _normalized_model_payload(doc: dict[str, Any] | None) -> dict[str, Any] | None:
    if not doc:
        return None

    try:
        validated = AIModel.model_validate(doc)
        return _json_safe_model_payload(validated.model_dump(mode="python"))
    except Exception:
        logger.exception("Failed to validate ai-models-filtered document for octo-head response")
        return _json_safe_model_payload(doc)


def _octo_agent_references(
    *,
    agent_ids: list[str],
    agent_names: list[str],
    agent_by_id: dict[str, dict[str, Any]],
    llm_model_by_key: dict[str, dict[str, Any]],
) -> list[CapabilityAgentReference]:
    references: list[CapabilityAgentReference] = []
    for index, agent_id in enumerate(agent_ids):
        agent_doc = agent_by_id.get(agent_id) or {}
        fallback_name = agent_names[index] if index < len(agent_names) else agent_id
        modality = str(agent_doc.get("modality") or "").strip() or None
        llm_model = str(agent_doc.get("llm_model") or "").strip() or None
        model_details = (
            _normalized_model_payload(llm_model_by_key.get(llm_model))
            if llm_model and llm_model_by_key.get(llm_model)
            else None
        )
        references.append(
            CapabilityAgentReference(
                id=agent_id,
                created_by=str(agent_doc.get("created_by") or "").strip(),
                created_at=str(agent_doc.get("created_at") or "").strip(),
                updated_at=str(agent_doc.get("updated_at") or "").strip(),
                name=str(agent_doc.get("name") or fallback_name or agent_id).strip() or agent_id,
                description=str(agent_doc.get("description") or "").strip(),
                modality=modality,
                system_prompt=str(agent_doc.get("system_prompt") or "").strip(),
                llm_model=llm_model,
                model_details=model_details,
            )
        )
    return references


def _octo_capability_from_doc(
    doc: dict[str, Any],
    *,
    category_by_id: dict[str, dict[str, Any]] | None = None,
    subcategory_by_id: dict[str, dict[str, Any]] | None = None,
    agent_by_id: dict[str, dict[str, Any]] | None = None,
    llm_model_by_key: dict[str, dict[str, Any]] | None = None,
    is_added: bool = True,
) -> OctoCapabilityResponse:
    task_category_id = str(doc.get("task_category_id") or "").strip()
    task_subcategory_id = str(doc.get("task_subcategory_id") or "").strip()
    goal_category_id = str(doc.get("goal_category_id") or "").strip()
    goal_subcategory_id = str(doc.get("goal_subcategory_id") or "").strip()
    agent_ids = _dedupe_preserve_order(
        [str(value).strip() for value in (doc.get("agent_ids") or [])]
    )
    contributing_user_ids = _dedupe_preserve_order(
        [str(value).strip() for value in (doc.get("contributing_user_ids") or [])]
    )
    contributing_community_ids = _dedupe_preserve_order(
        [str(value).strip() for value in (doc.get("contributing_community_ids") or [])]
    )
    agent_names = _normalize_label_list(doc.get("agent_names"))
    contributor_names = _normalize_label_list(doc.get("knowledge_contributor_names"))
    community_names = _normalize_label_list(doc.get("collab_community_names"))
    category_by_id = category_by_id or {}
    subcategory_by_id = subcategory_by_id or {}
    agent_by_id = agent_by_id or {}
    llm_model_by_key = llm_model_by_key or {}

    return OctoCapabilityResponse(
        id=str(doc.get("_id") or ""),
        title=str(doc.get("title") or "").strip() or "Untitled Capability",
        description=str(doc.get("description") or "").strip(),
        owner=str(doc.get("brand_id") or "").strip(),
        task_category=_octo_category_reference_from_doc(
            category_by_id.get(task_category_id)
        ),
        task_subcategory=_octo_subcategory_reference_from_doc(
            subcategory_by_id.get(task_subcategory_id)
        ),
        goal_category=_octo_category_reference_from_doc(
            category_by_id.get(goal_category_id)
        ),
        goal_subcategory=_octo_subcategory_reference_from_doc(
            subcategory_by_id.get(goal_subcategory_id)
        ),
        agent_orchestration_prompt=str(doc.get("agent_orchestration_prompt") or "").strip(),
        preview_assets=[
            {
                "media_url": asset.get("media_url", ""),
                "mime_type": asset.get("mime_type", ""),
                "order": asset.get("order", 0),
            }
            for asset in (doc.get("preview_assets") or [])
        ],
        agents_detail=_octo_agent_references(
            agent_ids=agent_ids,
            agent_names=agent_names,
            agent_by_id=agent_by_id,
            llm_model_by_key=llm_model_by_key,
        ),
        contributing_users=_octo_named_references(
            ids=contributing_user_ids,
            names=contributor_names,
        ),
        contributing_communities=_octo_named_references(
            ids=contributing_community_ids,
            names=community_names,
        ),
        agents=len(agent_ids),
        collab_communities=len(contributing_community_ids),
        knowledge_contributors=len(contributing_user_ids),
        is_added=is_added,
    )


async def _get_octo_head_by_brand_id(brand_id: str) -> dict[str, Any] | None:
    return await db.octo_head.find_one({"brand_id": brand_id.strip()})


async def _get_capability_doc(capability_id: str) -> dict[str, Any] | None:
    normalized_id = capability_id.strip()
    if not normalized_id:
        return None

    doc = await db.capability.find_one({"_id": normalized_id})
    if doc:
        return doc

    all_docs = await db.capability.find({}).to_list(length=10000)
    for item in all_docs:
        if str(item.get("_id")) == normalized_id:
            return item
    return None


async def _get_octo_head_capability_ids(brand_id: str | None) -> set[str]:
    if not brand_id:
        return set()
    octo_head_doc = await _get_octo_head_by_brand_id(brand_id)
    if not octo_head_doc:
        return set()
    return {
        str(value).strip()
        for value in (octo_head_doc.get("capability_ids") or [])
        if str(value).strip()
    }


async def _add_capability_to_octo_head(
    *,
    brand_id: str,
    created_by: str,
    capability_id: str,
) -> SavedOctoHeadReference:
    capability_doc = await _get_capability_doc(capability_id)
    if not capability_doc:
        raise HTTPException(404, "Capability not found")

    existing = await _get_octo_head_by_brand_id(brand_id)
    if existing:
        current_capability_ids = [
            str(value).strip()
            for value in existing.get("capability_ids", [])
            if str(value).strip()
        ]
        if capability_id not in current_capability_ids:
            current_capability_ids.append(capability_id)
            await db._update_one(
                db.octo_head,
                {"_id": existing["_id"]},
                {"$set": {"capability_ids": current_capability_ids}},
            )
        return SavedOctoHeadReference(
            id=str(existing["_id"]),
            brand_id=brand_id,
            title=existing.get("title", str(capability_doc.get("title") or "")),
            capability_ids=current_capability_ids,
            reused=True,
        )

    now = datetime.now(timezone.utc)
    octo_head = OctoHead(
        brand_id=brand_id,
        created_by=created_by,
        created_at=now,
        updated_at=now,
        title=str(capability_doc.get("title") or "Untitled Octo Head"),
        capability_ids=[capability_id],
        system_prompt=None,
    )
    result = await db._insert_one(
        db.octo_head,
        octo_head.model_dump(mode="python", exclude={"id"}),
    )
    return SavedOctoHeadReference(
        id=str(result.inserted_id),
        brand_id=brand_id,
        title=octo_head.title,
        capability_ids=octo_head.capability_ids,
        reused=False,
    )


async def _remove_capability_from_octo_head(
    *,
    brand_id: str,
    capability_id: str,
) -> SavedOctoHeadReference:
    existing = await _get_octo_head_by_brand_id(brand_id)
    if not existing:
        raise HTTPException(404, "Octo head not found")

    current_capability_ids = [
        str(value).strip()
        for value in existing.get("capability_ids", [])
        if str(value).strip()
    ]
    if capability_id not in current_capability_ids:
        raise HTTPException(404, "Capability is not linked to the octo head")

    updated_capability_ids = [
        existing_id for existing_id in current_capability_ids if existing_id != capability_id
    ]
    await db._update_one(
        db.octo_head,
        {"_id": existing["_id"]},
        {"$set": {"capability_ids": updated_capability_ids}},
    )
    return SavedOctoHeadReference(
        id=str(existing["_id"]),
        brand_id=brand_id,
        title=existing.get("title", ""),
        capability_ids=updated_capability_ids,
        reused=True,
    )


async def _upsert_octo_head(
    *,
    brand_id: str,
    created_by: str,
    draft: CapabilityGenerationResponse,
    capability_id: str,
) -> SavedOctoHeadReference:
    existing = await db.octo_head.find_one({"brand_id": brand_id})
    if existing:
        current_capability_ids = [
            str(value).strip()
            for value in existing.get("capability_ids", [])
            if str(value).strip()
        ]
        if capability_id not in current_capability_ids:
            current_capability_ids.append(capability_id)
            await db._update_one(
                db.octo_head,
                {"_id": existing["_id"]},
                {"$set": {"capability_ids": current_capability_ids}},
            )
        return SavedOctoHeadReference(
            id=str(existing["_id"]),
            brand_id=brand_id,
            title=existing.get("title", draft.title),
            capability_ids=current_capability_ids,
            reused=True,
        )

    now = datetime.now(timezone.utc)
    octo_head = OctoHead(
        brand_id=brand_id,
        created_by=created_by,
        created_at=now,
        updated_at=now,
        title=draft.title,
        capability_ids=[capability_id],
        system_prompt=None,
    )
    result = await db._insert_one(
        db.octo_head,
        octo_head.model_dump(mode="python", exclude={"id"}),
    )
    return SavedOctoHeadReference(
        id=str(result.inserted_id),
        brand_id=brand_id,
        title=octo_head.title,
        capability_ids=octo_head.capability_ids,
        reused=False,
    )


@router.post("/generate-draft")
async def generate_capability_draft(request: CapabilityDraftGenerationRequest):
    """Stream capability draft generation, reasoning, and tool activity."""
    return stream_capability_draft_sse(
        prompt=request.prompt,
        model=request.model,
    )


@router.get("/filter", response_model=CapabilityListResponse)
async def filter_capabilities(
    owner: Optional[str] = Query(None, description="Exact owner match"),
    octo_head_brand_id: Optional[str] = Query(
        None,
        description="Brand ID used to mark whether each capability is already added to that brand's octo head.",
    ),
    category: Optional[CapabilityCategoryType] = Query(
        None, description="Capability category (goal/task)"
    ),
    task_category_id: Optional[str] = Query(
        None,
        description="Exact task category ID filter.",
    ),
    task_subcategory_id: Optional[str] = Query(
        None,
        description="Exact task subcategory ID filter.",
    ),
    goal_category_id: Optional[str] = Query(
        None,
        description="Exact goal category ID filter.",
    ),
    goal_subcategory_id: Optional[str] = Query(
        None,
        description="Exact goal subcategory ID filter.",
    ),
    title_contains: Optional[str] = Query(None, description="Case-insensitive title search"),
    min_agents: Optional[int] = Query(None, ge=0),
    max_agents: Optional[int] = Query(None, ge=0),
    min_collab_communities: Optional[int] = Query(None, ge=0),
    max_collab_communities: Optional[int] = Query(None, ge=0),
    min_knowledge_contributors: Optional[int] = Query(None, ge=0),
    max_knowledge_contributors: Optional[int] = Query(None, ge=0),
    sort_by: str = Query(
        "created_at",
        pattern="^(title|owner|agents|collab_communities|knowledge_contributors|likes|protected_last_months|domains|followings|created_at|updated_at)$",
        description="Field to sort by",
    ),
    sort_order: str = Query(
        "desc",
        pattern="^(asc|desc)$",
        description="Sort order",
    ),
):
    if getattr(db, "db", None) is None or not hasattr(db, "capability"):
        raise HTTPException(500, "MongoDB capability collection is not initialized")

    query: dict[str, Any] = {}

    if owner:
        query["brand_id"] = owner.strip()
    if category == CapabilityCategoryType.TASK:
        query["task_category_id"] = {"$exists": True, "$ne": ""}
    elif category == CapabilityCategoryType.GOAL:
        query["goal_category_id"] = {"$exists": True, "$ne": ""}
    if task_category_id:
        query["task_category_id"] = task_category_id.strip()
    if task_subcategory_id:
        query["task_subcategory_id"] = task_subcategory_id.strip()
    if goal_category_id:
        query["goal_category_id"] = goal_category_id.strip()
    if goal_subcategory_id:
        query["goal_subcategory_id"] = goal_subcategory_id.strip()
    if title_contains:
        query["title"] = {"$regex": title_contains.strip(), "$options": "i"}

    projection = {
        "_id": 0,
        "description": 1,
        "title": 1,
        "brand_id": 1,
        "is_published": 1,
        "is_cloned": 1,
        "likes": 1,
        "protected_last_months": 1,
        "protected_last_months_trend": 1,
        "domains": 1,
        "followings": 1,
        "agent_names": 1,
        "collab_community_names": 1,
        "knowledge_contributor_names": 1,
        "task_category_id": 1,
        "task_subcategory_id": 1,
        "goal_category_id": 1,
        "goal_subcategory_id": 1,
        "agent_ids": 1,
        "contributing_community_ids": 1,
        "contributing_user_ids": 1,
        "created_at": 1,
        "updated_at": 1,
    }

    sort_field = SORT_FIELD_MAP.get(sort_by, "created_at")
    mongo_sort_direction = DESCENDING if sort_order == "desc" else ASCENDING

    projection["_id"] = 1

    try:
        docs = await db.capability.find(query, projection).sort(
            sort_field
            if sort_field
            in {
                "title",
                "brand_id",
                "likes",
                "protected_last_months",
                "domains",
                "followings",
                "created_at",
                "updated_at",
            }
            else "created_at",
            mongo_sort_direction
            if sort_field
            in {
                "title",
                "brand_id",
                "likes",
                "protected_last_months",
                "domains",
                "followings",
                "created_at",
                "updated_at",
            }
            else DESCENDING,
        ).to_list(length=10000)
    except Exception as exc:
        logger.exception("Failed to filter capabilities from MongoDB")
        sentry_sdk.capture_exception(exc)
        raise HTTPException(500, "Failed to filter capabilities") from exc

    added_capability_ids = await _get_octo_head_capability_ids(octo_head_brand_id)
    capabilities = []
    for doc in docs:
        summary = await _capability_summary_from_doc(doc)
        summary.is_added = summary.id in added_capability_ids
        capabilities.append(summary)

    def matches_range(value: int, minimum: Optional[int], maximum: Optional[int]) -> bool:
        if minimum is not None and value < minimum:
            return False
        if maximum is not None and value > maximum:
            return False
        return True

    capabilities = [
        item
        for item in capabilities
        if matches_range(item.agents, min_agents, max_agents)
        and matches_range(
            item.collab_communities,
            min_collab_communities,
            max_collab_communities,
        )
        and matches_range(
            item.knowledge_contributors,
            min_knowledge_contributors,
            max_knowledge_contributors,
        )
    ]

    if sort_field in {
        "agents",
        "collab_communities",
        "knowledge_contributors",
        "likes",
        "protected_last_months",
        "domains",
        "followings",
        "brand_id",
    }:
        reverse = sort_order == "desc"
        key_map = {
            "agents": lambda item: item.agents,
            "collab_communities": lambda item: item.collab_communities,
            "knowledge_contributors": lambda item: item.knowledge_contributors,
            "likes": lambda item: item.likes,
            "protected_last_months": lambda item: item.protected_last_months,
            "domains": lambda item: item.domains,
            "followings": lambda item: item.followings,
            "brand_id": lambda item: item.owner.lower(),
        }
        capabilities = sorted(capabilities, key=key_map[sort_field], reverse=reverse)

    return CapabilityListResponse(
        status="success",
        count=len(capabilities),
        capabilities=capabilities,
    )


@router.get(
    "/{capability_id}/edit-page",
    response_model=CapabilityEditPageResponse,
)
async def get_capability_edit_page(capability_id: str):
    """Load hydrated capability edit-page payload after user clicks edit."""
    if getattr(db, "db", None) is None or not hasattr(db, "capability"):
        raise HTTPException(500, "MongoDB capability collection is not initialized")

    capability_doc = await _get_capability_doc(capability_id)
    if not capability_doc:
        raise HTTPException(404, "Capability not found")

    try:
        return await _build_capability_edit_page_payload(capability_doc)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to build capability edit page payload")
        sentry_sdk.capture_exception(exc)
        raise HTTPException(500, "Failed to load capability edit page") from exc


@router.patch(
    "/{capability_id}/edit-page",
    response_model=CapabilityEditPageResponse,
)
async def update_capability_edit_page(
    capability_id: str,
    request: CapabilityEditUpdateRequest,
):
    """Apply edits for capability title/description/assets/relations and return fresh payload."""
    if getattr(db, "db", None) is None or not hasattr(db, "capability"):
        raise HTTPException(500, "MongoDB capability collection is not initialized")

    capability_doc = await _get_capability_doc(capability_id)
    if not capability_doc:
        raise HTTPException(404, "Capability not found")

    update_fields: dict[str, Any] = {}

    if request.title is not None:
        update_fields["title"] = _normalize_title(request.title)

    if request.description is not None:
        normalized_description = str(request.description).strip()
        if not normalized_description:
            raise HTTPException(422, "description cannot be empty")
        update_fields["description"] = normalized_description

    if request.preview_assets is not None:
        normalized_assets: list[dict[str, Any]] = []
        for asset in request.preview_assets:
            media_url = str(asset.media_url or "").strip()
            mime_type = str(asset.mime_type or "").strip()
            if not media_url:
                raise HTTPException(422, "preview_assets.media_url cannot be empty")
            if not mime_type:
                raise HTTPException(422, "preview_assets.mime_type cannot be empty")
            normalized_assets.append(
                {
                    "media_url": media_url,
                    "mime_type": mime_type,
                    "order": _to_non_negative_int(asset.order, default=0),
                }
            )
        update_fields["preview_assets"] = normalized_assets

    if request.agent_ids is not None:
        normalized_agent_ids = _dedupe_preserve_order(request.agent_ids)
        update_fields["agent_ids"] = normalized_agent_ids
        update_fields["agent_names"] = await _resolve_agent_names(normalized_agent_ids)

    if request.contributing_community_ids is not None:
        update_fields["contributing_community_ids"] = _dedupe_preserve_order(
            request.contributing_community_ids
        )

    if request.collab_community_names is not None:
        update_fields["collab_community_names"] = _dedupe_preserve_order(
            _normalize_label_list(request.collab_community_names)
        )

    if request.contributing_user_ids is not None:
        update_fields["contributing_user_ids"] = _dedupe_preserve_order(
            request.contributing_user_ids
        )

    if request.knowledge_contributor_names is not None:
        update_fields["knowledge_contributor_names"] = _dedupe_preserve_order(
            _normalize_label_list(request.knowledge_contributor_names)
        )

    if update_fields:
        update_fields["updated_at"] = datetime.now(timezone.utc)
        try:
            await db._update_one(
                db.capability,
                {"_id": capability_doc["_id"]},
                {"$set": update_fields},
            )
        except Exception as exc:
            logger.exception("Failed to update capability edit page payload")
            sentry_sdk.capture_exception(exc)
            raise HTTPException(500, "Failed to update capability edit page") from exc
        capability_doc = dict(capability_doc)
        capability_doc.update(update_fields)

    return await _build_capability_edit_page_payload(capability_doc)


@router.post(
    "/octo-head/add",
    response_model=CapabilityOctoHeadMutationResponse,
)
async def add_capability_to_octo_head(request: CapabilityOctoHeadMutationRequest):
    try:
        octo_head = await _add_capability_to_octo_head(
            brand_id=request.brand_id,
            created_by=request.created_by,
            capability_id=request.capability_id,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to add capability to octo head")
        sentry_sdk.capture_exception(exc)
        raise HTTPException(500, "Failed to add capability to octo head") from exc

    return CapabilityOctoHeadMutationResponse(
        action="added",
        capability_id=request.capability_id,
        octo_head=octo_head,
    )


@router.post(
    "/octo-head/remove",
    response_model=CapabilityOctoHeadMutationResponse,
)
async def remove_capability_from_octo_head(request: CapabilityOctoHeadMutationRequest):
    try:
        octo_head = await _remove_capability_from_octo_head(
            brand_id=request.brand_id,
            capability_id=request.capability_id,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to remove capability from octo head")
        sentry_sdk.capture_exception(exc)
        raise HTTPException(500, "Failed to remove capability from octo head") from exc

    return CapabilityOctoHeadMutationResponse(
        action="removed",
        capability_id=request.capability_id,
        octo_head=octo_head,
    )


@router.get(
    "/octo-head/{brand_id}",
    response_model=OctoHeadByBrandResponse,
)
async def get_octo_head_for_brand(brand_id: str):
    octo_head_doc = await _get_octo_head_by_brand_id(brand_id)
    if not octo_head_doc:
        raise HTTPException(404, "Octo head not found")

    linked_ids = [
        str(value).strip()
        for value in (octo_head_doc.get("capability_ids") or [])
        if str(value).strip()
    ]
    all_capability_docs = await db.capability.find({}).to_list(length=10000)
    capability_by_id = {
        str(doc.get("_id")): doc
        for doc in all_capability_docs
    }
    category_by_id = {}
    if hasattr(db, "capability_category"):
        category_by_id = {
            str(doc.get("_id")): doc
            for doc in await db.capability_category.find({}).to_list(length=10000)
        }
    subcategory_by_id = {}
    if hasattr(db, "capability_subcategory"):
        subcategory_by_id = {
            str(doc.get("_id")): doc
            for doc in await db.capability_subcategory.find({}).to_list(length=10000)
        }
    agent_by_id = {}
    if hasattr(db, "agent"):
        agent_by_id = {
            str(doc.get("_id")): doc
            for doc in await db.agent.find({}).to_list(length=10000)
        }
    llm_model_by_key = {}
    if hasattr(db, "llm_models"):
        for doc in await db.llm_models.find({}).to_list(length=10000):
            model_id = str(doc.get("id") or "").strip()
            mongo_id = str(doc.get("_id") or "").strip()
            if model_id:
                llm_model_by_key[model_id] = doc
            if mongo_id:
                llm_model_by_key[mongo_id] = doc
    capabilities = [
        _octo_capability_from_doc(
            capability_by_id[capability_id],
            category_by_id=category_by_id,
            subcategory_by_id=subcategory_by_id,
            agent_by_id=agent_by_id,
            llm_model_by_key=llm_model_by_key,
            is_added=True,
        )
        for capability_id in linked_ids
        if capability_id in capability_by_id
    ]

    return OctoHeadByBrandResponse(
        octo_head=OctoHeadDetailReference(
            id=str(octo_head_doc.get("_id")),
            title=str(octo_head_doc.get("title") or ""),
            reused=True,
        ),
        capabilities=capabilities,
    )


@router.post("/save-approved", response_model=CapabilitySaveApprovedResponse)
async def save_approved_capability(request: CapabilitySaveApprovedRequest):
    """Persist a frontend-approved capability draft."""
    try:
        invalid_model_references = await _find_invalid_agent_model_references(
            request.capability
        )
        if invalid_model_references:
            invalid_pairs = ", ".join(
                f"{reference.agent_name}={reference.llm_model or '<missing>'}"
                for reference in invalid_model_references
            )
            raise HTTPException(
                422,
                "Capability draft contains llm_model values that do not exist in "
                f"ai-models-filtered.id: {invalid_pairs}",
            )
        task_category = await _get_or_create_category(
            brand_id=request.brand_id,
            created_by=request.created_by,
            title=request.capability.task,
            category_type=CapabilityCategoryType.TASK,
        )
        task_subcategory = await _get_or_create_subcategory(
            brand_id=request.brand_id,
            created_by=request.created_by,
            title=request.capability.sub_task,
            category_id=task_category.id,
        )
        goal_category = await _get_or_create_category(
            brand_id=request.brand_id,
            created_by=request.created_by,
            title=request.capability.goal,
            category_type=CapabilityCategoryType.GOAL,
        )
        goal_subcategory = await _get_or_create_subcategory(
            brand_id=request.brand_id,
            created_by=request.created_by,
            title=request.capability.sub_goal,
            category_id=goal_category.id,
        )
        agents = await _create_agents(
            brand_id=request.brand_id,
            created_by=request.created_by,
            draft=request.capability,
        )
        capability_id = await _create_capability(
            brand_id=request.brand_id,
            created_by=request.created_by,
            draft=request.capability,
            task_category_id=task_category.id,
            task_subcategory_id=task_subcategory.id,
            goal_category_id=goal_category.id,
            goal_subcategory_id=goal_subcategory.id,
            agent_ids=[agent.id for agent in agents],
        )
        octo_head = await _upsert_octo_head(
            brand_id=request.brand_id,
            created_by=request.created_by,
            draft=request.capability,
            capability_id=capability_id,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Failed to persist approved capability")
        sentry_sdk.capture_exception(exc)
        raise HTTPException(500, "Failed to save approved capability") from exc

    return CapabilitySaveApprovedResponse(
        capability_id=capability_id,
        task_category=task_category,
        task_subcategory=task_subcategory,
        goal_category=goal_category,
        goal_subcategory=goal_subcategory,
        agents=agents,
        octo_head=octo_head,
    )
