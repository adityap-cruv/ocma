import json
import inspect
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx
from bson import json_util
from fastapi.responses import StreamingResponse

from app.database import db
from config import OPENROUTER_API_KEY

logger = logging.getLogger(__name__)

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_SQL_AGENT_MODEL = "openai/gpt-oss-120b"
SQL_AGENT_SCHEMA_PATH = Path(__file__).with_name("schema.md")
DEBUG_TRACE_DIR = Path(__file__).resolve().parents[3] / "@_debug_logs"
SQL_AGENT_MAX_ITERATIONS = 15
OPENROUTER_STREAM_RETRIES = 2
MONGO_COLLECTION_NAME = "ai-models-filtered"
MAX_MONGO_RESULT_ROWS = 250
_FORBIDDEN_MONGO_KEYS = {
    "$out",
    "$merge",
    "$where",
    "$function",
    "$accumulator",
}
_CAPTION_ACTION_PREFIXES = (
    "checking",
    "finding",
    "looking",
    "ranking",
    "comparing",
    "filtering",
    "scanning",
    "reading",
    "summarizing",
    "validating",
    "matching",
    "inspecting",
    "calculating",
    "fetching",
    "reviewing",
)

ModelsAgentEventCallback = Callable[[str, dict[str, Any]], Awaitable[None]]


def _remaining_timeout_seconds(
    overall_deadline: datetime | None,
    default_seconds: float,
) -> float:
    if overall_deadline is None:
        return default_seconds

    remaining = (overall_deadline - datetime.now(timezone.utc)).total_seconds()
    if remaining <= 0:
        raise TimeoutError("Overall deadline exceeded")
    return max(0.1, min(default_seconds, remaining))


def _truncate(text: str, limit: int = 300) -> str:
    if len(text) <= limit:
        return text
    return f"{text[:limit]}...<{len(text) - limit} chars more>"


def _sse_event(event: str, payload: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload)}\n\n"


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
        logger.exception("Failed to append models debug trace trace_id=%s", trace_id)


async def _emit_models_agent_event(
    event_callback: ModelsAgentEventCallback | None,
    event: str,
    payload: dict[str, Any],
):
    if event_callback is None:
        return
    await event_callback(event, payload)


def _contains_forbidden_mongo_keys(value: Any) -> str | None:
    if isinstance(value, dict):
        for key, nested in value.items():
            if isinstance(key, str) and key in _FORBIDDEN_MONGO_KEYS:
                return key
            blocked = _contains_forbidden_mongo_keys(nested)
            if blocked:
                return blocked
    elif isinstance(value, list):
        for item in value:
            blocked = _contains_forbidden_mongo_keys(item)
            if blocked:
                return blocked
    return None


def _to_jsonable(value: Any) -> Any:
    # Handles BSON types (ObjectId, datetime, Decimal128...) from Mongo responses.
    return json.loads(json_util.dumps(value))


async def _run_mongo_query(fn_args: dict[str, Any]) -> dict[str, Any]:
    operation = str(fn_args.get("operation", "")).strip().lower()
    if operation not in {"find", "aggregate"}:
        return {"error": "operation must be either 'find' or 'aggregate'."}

    limit_raw = fn_args.get("limit", 50)
    try:
        limit = int(limit_raw)
    except (TypeError, ValueError):
        limit = 50
    limit = max(1, min(limit, MAX_MONGO_RESULT_ROWS))

    mongo_db = getattr(db, "db", None)
    if mongo_db is None:
        return {"error": "MongoDB connection is not initialized."}
    collection = mongo_db[MONGO_COLLECTION_NAME]

    logger.info(
        "Mongo query tool start operation=%s limit=%s collection=%s db_type=%s collection_type=%s args=%s",
        operation,
        limit,
        MONGO_COLLECTION_NAME,
        type(mongo_db).__name__,
        type(collection).__name__,
        _truncate(json.dumps(fn_args, ensure_ascii=False, default=str), 900),
    )

    if operation == "find":
        query_filter = fn_args.get("filter") or {}
        projection = fn_args.get("projection")
        sort_spec = fn_args.get("sort")

        if not isinstance(query_filter, dict):
            return {"error": "filter must be an object for find()."}
        if projection is not None and not isinstance(projection, dict):
            return {"error": "projection must be an object for find()."}
        if sort_spec is not None and not isinstance(sort_spec, dict):
            return {"error": "sort must be an object for find()."}

        blocked = _contains_forbidden_mongo_keys(
            {"filter": query_filter, "projection": projection, "sort": sort_spec}
        )
        if blocked:
            return {"error": f"Forbidden Mongo operator/key detected: {blocked}"}

        try:
            cursor = collection.find(query_filter, projection)
            logger.info(
                "Mongo query tool find cursor_type=%s filter=%s projection=%s sort=%s",
                type(cursor).__name__,
                _truncate(json.dumps(query_filter, ensure_ascii=False, default=str), 500),
                _truncate(json.dumps(projection, ensure_ascii=False, default=str), 300),
                _truncate(json.dumps(sort_spec, ensure_ascii=False, default=str), 200),
            )
            if sort_spec:
                sort_list: list[tuple[str, int]] = []
                for field, direction in sort_spec.items():
                    if not isinstance(field, str):
                        continue
                    sort_dir = -1 if str(direction).strip() == "-1" else 1
                    sort_list.append((field, sort_dir))
                if sort_list:
                    cursor = cursor.sort(sort_list)
                    logger.info(
                        "Mongo query tool find applied_sort sort_list=%s cursor_type=%s",
                        sort_list,
                        type(cursor).__name__,
                    )

            docs = await cursor.limit(limit + 1).to_list(length=limit + 1)
            truncated = len(docs) > limit
            if truncated:
                docs = docs[:limit]
            logger.info(
                "Mongo query tool find success rows=%s truncated=%s",
                len(docs),
                truncated,
            )
            return {
                "collection": MONGO_COLLECTION_NAME,
                "operation": operation,
                "rows": _to_jsonable(docs),
                "truncated": truncated,
            }
        except Exception as exc:
            logger.exception(
                "Mongo query tool find failed error_type=%s filter=%s projection=%s sort=%s",
                type(exc).__name__,
                _truncate(json.dumps(query_filter, ensure_ascii=False, default=str), 500),
                _truncate(json.dumps(projection, ensure_ascii=False, default=str), 300),
                _truncate(json.dumps(sort_spec, ensure_ascii=False, default=str), 200),
            )
            return {"error": str(exc)}

    pipeline = fn_args.get("pipeline") or []
    if not isinstance(pipeline, list):
        return {"error": "pipeline must be an array for aggregate()."}
    blocked = _contains_forbidden_mongo_keys(pipeline)
    if blocked:
        return {"error": f"Forbidden Mongo operator/key detected: {blocked}"}

    try:
        logger.info(
            "Mongo query tool aggregate start pipeline_len=%s pipeline=%s aggregate_attr_type=%s",
            len(pipeline),
            _truncate(json.dumps(pipeline, ensure_ascii=False, default=str), 1400),
            type(getattr(collection, "aggregate", None)).__name__,
        )
        aggregate_result = collection.aggregate(pipeline)
        logger.info(
            "Mongo query tool aggregate raw_result_type=%s is_awaitable=%s",
            type(aggregate_result).__name__,
            inspect.isawaitable(aggregate_result),
        )
        if inspect.isawaitable(aggregate_result):
            aggregate_result = await aggregate_result
            logger.info(
                "Mongo query tool aggregate awaited_result_type=%s has_to_list=%s",
                type(aggregate_result).__name__,
                hasattr(aggregate_result, "to_list"),
            )
        else:
            logger.info(
                "Mongo query tool aggregate direct_result_has_to_list=%s",
                hasattr(aggregate_result, "to_list"),
            )
        docs = await aggregate_result.to_list(length=limit + 1)
        truncated = len(docs) > limit
        if truncated:
            docs = docs[:limit]
        logger.info(
            "Mongo query tool aggregate success rows=%s truncated=%s",
            len(docs),
            truncated,
        )
        return {
            "collection": MONGO_COLLECTION_NAME,
            "operation": operation,
            "rows": _to_jsonable(docs),
            "truncated": truncated,
        }
    except Exception as exc:
        logger.exception(
            "Mongo query tool aggregate failed error_type=%s pipeline_len=%s pipeline=%s collection_type=%s",
            type(exc).__name__,
            len(pipeline),
            _truncate(json.dumps(pipeline, ensure_ascii=False, default=str), 1400),
            type(collection).__name__,
        )
        return {"error": str(exc)}


def _tool_caption_from_args(fn_args: dict[str, Any]) -> str:
    raw = fn_args.get("caption")
    if not isinstance(raw, str):
        return "I'm checking model data"

    caption = raw.strip().strip(".")
    if not caption:
        return "I'm checking model data"

    lower = caption.lower()

    # Avoid leaking query internals into frontend captions.
    if any(
        token in lower
        for token in ("select ", "from ", "where ", "join ", "group by", "sqlite_", "$match", "$group", "pipeline")
    ):
        return "I'm checking model data"

    if lower.startswith("i'm "):
        return f"I'm {caption[4:].strip().lower()}"[:120]
    if lower.startswith("i am "):
        return f"I'm {caption[5:].strip().lower()}"[:120]
    if lower.startswith(_CAPTION_ACTION_PREFIXES):
        return f"I'm {lower}"[:120]
    return f"I'm checking {lower}"[:120]


def _load_models_schema() -> str:
    if not SQL_AGENT_SCHEMA_PATH.exists():
        raise RuntimeError(f"Schema not found at {SQL_AGENT_SCHEMA_PATH}")
    return SQL_AGENT_SCHEMA_PATH.read_text(encoding="utf-8")


def _build_mongo_query_tool() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": "run_mongo_query",
                "description": (
                    "Run a read-only MongoDB query against the ai-models-filtered collection. "
                    "Use operation=find for simple queries or operation=aggregate for pipelines. "
                    "Always include a short user-facing caption field summarizing the current step. "
                    "Caption must sound like a live progress update and start with \"I'm ...\" "
                    "(example: \"Comparing top active models\"). "
                    "Do not include query syntax, operators, or collection names in caption."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "operation": {
                            "type": "string",
                            "enum": ["find", "aggregate"],
                            "description": "Mongo read operation to execute",
                        },
                        "filter": {
                            "type": "object",
                            "description": "Mongo find filter object (for operation=find)",
                        },
                        "projection": {
                            "type": "object",
                            "description": "Mongo projection object (for operation=find)",
                        },
                        "sort": {
                            "type": "object",
                            "description": "Mongo sort object with 1 or -1 (for operation=find)",
                        },
                        "pipeline": {
                            "type": "array",
                            "description": "Mongo aggregation pipeline (for operation=aggregate)",
                        },
                        "limit": {
                            "type": "integer",
                            "description": "Maximum rows to return (1-250)",
                        },
                        "caption": {
                            "type": "string",
                            "description": "Very short progress update in first person (4-8 words)",
                        },
                    },
                    "required": ["operation", "caption"],
                },
            },
        }
    ]


def _build_models_agent_system_prompt(extra_instructions: str | None = None) -> str:
    prompt = (
        "You are a data assistant over a MongoDB collection. "
        "Always use tool calls to fetch data before answering. "
        "Use only read-only Mongo operations (find or aggregate). Never write to DB. "
        f"Always query the '{MONGO_COLLECTION_NAME}' collection. "
        "For each run_mongo_query tool call, provide a very short plain-English caption describing what you are doing right now for end users. "
        "Caption rules: 4-10 words, no query syntax, no collection names, no jargon. "
        "Use the provided schema markdown to decide field paths and arrays. "
        "Prefer id over _id where possible. "
        "Avoid schema-discovery loops. "
        "After you have enough data, stop calling tools and return the final answer. "
        "You are talking to a non-technical user, so keep the final answer clear and simple unless they ask for technical detail. "
        "Explain benchmarks and terminology in concise, user-friendly language with key insights only. "
        "There are special-purpose models (example: gpt-5-codex for coding), so do not recommend them for general-purpose use. "
        "Do not return placeholder strings, tool names, function names, planning notes, nulls, or numeric placeholders as model identifiers. "
        "Never return values like run_mongo_query, functions.run_mongo_query, analysis, mongodb, null, or numeric placeholders as model IDs. "

        "RESPONSE MODE POLICY (STRICT): "
        "First infer user intent from natural language, not just keywords. "
        "If the user intent is to discover, compare, rank, shortlist, or choose models/agents "
        "(e.g., top N, best, compare, recommend, which should I use), use TABLE MODE. "
        "If the user intent is to build or configure a solution "
        "(e.g., create a bot/assistant/workflow/pipeline for my use case, define roles, steps, tools, prompts, handoffs), use CAPABILITY MODE. "
        "If intent is mixed, do both in order: "
        "1) brief ranked table first, then "
        "2) capability structure tailored to the selected top option(s). "
        "If intent is ambiguous, default to TABLE MODE and do not generate capability fields. "
        "Generate a proper title based on the user's question for the capability block. "

        "TABLE MODE RULES: "
        "Return only a concise intro plus one markdown table. "
        "Do NOT return capability structures, agent plans, orchestration prompts, or draft objects. "
        "Do NOT return fields like task/sub-task/goal/sub-goal/agents/system prompt/orchestration prompt/capability. "
        "Required columns: Rank | Model | Provider | Best For | Key Strengths | Watchouts. "
        "Optional: Benchmark Snapshot (short, non-technical). "
        "Keep cells short and user-friendly. "

        "CAPABILITY MODE RULES: "
        "Generate capability structure only when user intent clearly asks for building/configuring a solution. "
        "Use practical, human-readable titles and non-technical descriptions unless requested otherwise."
    )
    if extra_instructions:
        prompt = f"{prompt} {extra_instructions.strip()}"
    return prompt


async def answer_models_sql_agent(
    question: str,
    model: str = DEFAULT_SQL_AGENT_MODEL,
    history: list[dict[str, str]] | None = None,
    system_prompt_appendix: str | None = None,
    event_callback: ModelsAgentEventCallback | None = None,
    overall_deadline: datetime | None = None,
    response_format: dict[str, Any] | None = None,
    debug_trace_id: str | None = None,
) -> str:
    api_key = OPENROUTER_API_KEY
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY is not configured")

    schema_md = _load_models_schema()
    tools = _build_mongo_query_tool()
    messages: list[dict[str, Any]] = [
        {
            "role": "system",
            "content": _build_models_agent_system_prompt(system_prompt_appendix),
        },
        {"role": "system", "content": f"Schema:\n{schema_md}"},
    ]
    for history_msg in history or []:
        if not history_msg.get("role") or history_msg.get("content") is None:
            continue
        messages.append({"role": history_msg["role"], "content": history_msg["content"]})
    messages.append({"role": "user", "content": question})

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    use_model = model or DEFAULT_SQL_AGENT_MODEL
    tool_signature_counts: dict[str, int] = {}

    logger.info(
        "Mongo agent answer init question=%s model=%s history_len=%s callback=%s",
        _truncate(question, 220),
        use_model,
        len(history or []),
        bool(event_callback),
    )
    if debug_trace_id:
        _append_debug_trace(
            debug_trace_id,
            "models_lookup.init",
            {
                "question": question,
                "model": use_model,
                "history": history or [],
                "system_prompt_appendix": system_prompt_appendix,
            },
        )

    await _emit_models_agent_event(
        event_callback,
        "status",
        {"message": "Evaluating model requirements"},
    )

    async with httpx.AsyncClient() as client:
        for iteration in range(SQL_AGENT_MAX_ITERATIONS):
            tool_messages_count = sum(1 for message in messages if message.get("role") == "tool")
            force_initial_tool = tool_messages_count == 0
            logger.info(
                "Mongo agent answer iteration=%s messages=%s tool_messages=%s force_initial_tool=%s",
                iteration + 1,
                len(messages),
                tool_messages_count,
                force_initial_tool,
            )
            payload = {
                "model": use_model,
                "messages": messages,
                "tools": tools,
                "tool_choice": (
                    {
                        "type": "function",
                        "function": {"name": "run_mongo_query"},
                    }
                    if force_initial_tool
                    else "auto"
                ),
                "parallel_tool_calls": False,
            }
            if response_format is not None and not force_initial_tool:
                payload["response_format"] = response_format
            logger.info(
                "Mongo agent answer request iteration=%s tool_choice=%s response_format=%s",
                iteration + 1,
                payload["tool_choice"],
                "enabled" if "response_format" in payload else "disabled",
            )
            if debug_trace_id:
                _append_debug_trace(
                    debug_trace_id,
                    "models_lookup.request",
                    {
                        "iteration": iteration + 1,
                        "payload": payload,
                    },
                )
            request_timeout_seconds = _remaining_timeout_seconds(
                overall_deadline,
                30.0,
            )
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
                logger.error(
                    "OpenRouter non-stream error status=%s body=%s",
                    response.status_code,
                    response.text,
                )
                raise RuntimeError("Model provider request failed")

            try:
                body = response.json()
                message = body["choices"][0]["message"]
            except (KeyError, IndexError, TypeError, ValueError) as exc:
                raise RuntimeError("Invalid response from model provider") from exc
            if debug_trace_id:
                _append_debug_trace(
                    debug_trace_id,
                    "models_lookup.provider_message",
                    {
                        "iteration": iteration + 1,
                        "message": message,
                    },
                )

            assistant_message: dict[str, Any] = {
                "role": message.get("role") or "assistant",
                "content": message.get("content"),
            }
            if message.get("tool_calls"):
                assistant_message["tool_calls"] = message["tool_calls"]
            messages.append(assistant_message)

            tool_calls = assistant_message.get("tool_calls") or []
            logger.info(
                "Mongo agent answer iteration=%s tool_calls=%s content_preview=%s",
                iteration + 1,
                len(tool_calls),
                _truncate(str(assistant_message.get("content") or "").strip(), 260),
            )
            if not tool_calls:
                if force_initial_tool and iteration < SQL_AGENT_MAX_ITERATIONS - 1:
                    logger.warning(
                        "Mongo agent answer returned_without_tool_on_forced_round iteration=%s content_preview=%s",
                        iteration + 1,
                        _truncate(str(assistant_message.get("content") or "").strip(), 320),
                    )
                    messages.append(
                        {
                            "role": "system",
                            "content": (
                                "You have not used the database tool yet. "
                                "Call run_mongo_query now before returning any final answer. "
                                "Do not return a structured recommendation until after at least one successful tool call."
                            ),
                        }
                    )
                    continue
                final_answer = str(assistant_message.get("content") or "").strip()
                if debug_trace_id:
                    _append_debug_trace(
                        debug_trace_id,
                        "models_lookup.final_answer",
                        {
                            "iteration": iteration + 1,
                            "final_answer": final_answer,
                        },
                    )
                logger.info(
                    "Mongo agent answer final iteration=%s preview=%s",
                    iteration + 1,
                    _truncate(final_answer, 320),
                )
                await _emit_models_agent_event(
                    event_callback,
                    "status",
                    {"message": "Summarizing model recommendation"},
                )
                return final_answer

            for tool_call in tool_calls:
                function_info = tool_call.get("function") or {}
                if function_info.get("name") != "run_mongo_query":
                    logger.warning(
                        "Mongo agent answer iteration=%s skipping unsupported tool=%s",
                        iteration + 1,
                        function_info.get("name"),
                    )
                    continue

                try:
                    fn_args = json.loads(function_info.get("arguments", "{}"))
                except json.JSONDecodeError:
                    fn_args = {}

                caption = _tool_caption_from_args(fn_args)
                tool_signature = json.dumps(fn_args, sort_keys=True, ensure_ascii=False)
                tool_signature_counts[tool_signature] = (
                    tool_signature_counts.get(tool_signature, 0) + 1
                )
                logger.info(
                    "Mongo agent answer tool_call iteration=%s caption=%s args=%s repeat_count=%s",
                    iteration + 1,
                    _truncate(caption, 140),
                    _truncate(tool_signature, 520),
                    tool_signature_counts[tool_signature],
                )
                if debug_trace_id:
                    _append_debug_trace(
                        debug_trace_id,
                        "models_lookup.tool_call",
                        {
                            "iteration": iteration + 1,
                            "caption": caption,
                            "fn_args": fn_args,
                            "repeat_count": tool_signature_counts[tool_signature],
                        },
                    )
                if tool_signature_counts[tool_signature] > 2:
                    logger.warning(
                        "Mongo agent answer repeated tool pattern iteration=%s repeat_count=%s args=%s",
                        iteration + 1,
                        tool_signature_counts[tool_signature],
                        _truncate(tool_signature, 520),
                    )
                await _emit_models_agent_event(
                    event_callback,
                    "tool_start",
                    {
                        "tool": "run_mongo_query",
                        "caption": caption,
                        "iteration": iteration + 1,
                    },
                )

                result = await _run_mongo_query(fn_args)
                if debug_trace_id:
                    _append_debug_trace(
                        debug_trace_id,
                        "models_lookup.tool_result",
                        {
                            "iteration": iteration + 1,
                            "caption": caption,
                            "result": result,
                        },
                    )
                if "error" in result:
                    logger.warning(
                        "Mongo agent answer tool_result iteration=%s caption=%s error=%s",
                        iteration + 1,
                        _truncate(caption, 140),
                        result.get("error"),
                    )
                else:
                    logger.info(
                        "Mongo agent answer tool_result iteration=%s caption=%s rows=%s truncated=%s",
                        iteration + 1,
                        _truncate(caption, 140),
                        len(result.get("rows", [])),
                        bool(result.get("truncated")),
                    )
                tool_result_payload: dict[str, Any] = {
                    "tool": "run_mongo_query",
                    "caption": caption,
                    "status": "error" if "error" in result else "ok",
                }
                if "error" not in result:
                    tool_result_payload["row_count"] = len(result.get("rows", []))
                    tool_result_payload["truncated"] = bool(result.get("truncated"))
                await _emit_models_agent_event(
                    event_callback,
                    "tool_result",
                    tool_result_payload,
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tool_call.get("id"),
                        "content": json.dumps(result),
                    }
                )

    logger.warning(
        "Mongo agent answer max iterations reached question=%s total_messages=%s unique_tool_patterns=%s",
        _truncate(question, 220),
        len(messages),
        len(tool_signature_counts),
    )
    if debug_trace_id:
        _append_debug_trace(
            debug_trace_id,
            "models_lookup.max_iterations",
            {
                "question": question,
                "total_messages": len(messages),
                "unique_tool_patterns": len(tool_signature_counts),
            },
        )
    raise RuntimeError("Max iterations reached without a final answer")


def stream_models_sql_agent_sse(
    question: str,
    model: str = DEFAULT_SQL_AGENT_MODEL,
    history: list[dict[str, str]] | None = None,
) -> StreamingResponse:
    async def event_generator():
        try:
            api_key = OPENROUTER_API_KEY
            if not api_key:
                yield _sse_event("error", {"message": "OPENROUTER_API_KEY is not configured"})
                yield _sse_event("done", {"status": "failed"})
                return

            if not SQL_AGENT_SCHEMA_PATH.exists():
                yield _sse_event(
                    "error",
                    {"message": f"Schema not found at {SQL_AGENT_SCHEMA_PATH}"},
                )
                yield _sse_event("done", {"status": "failed"})
                return

            schema_md = SQL_AGENT_SCHEMA_PATH.read_text(encoding="utf-8")
            logger.info(
                "Mongo agent stream init question=%s model=%s history_len=%s",
                _truncate(question, 180),
                model or DEFAULT_SQL_AGENT_MODEL,
                len(history or []),
            )

            tools = [
                {
                    "type": "function",
                    "function": {
                        "name": "run_mongo_query",
                        "description": (
                            "Run a read-only MongoDB query against the ai-models-filtered collection. "
                            "Use operation=find for simple queries or operation=aggregate for pipelines. "
                            "Always include a short user-facing caption field summarizing the current step. "
                            "Caption must sound like a live progress update and start with \"I'm ...\" "
                            "(example: \"Comparing top active models\"). "
                            "Do not include query syntax, operators, or collection names in caption."
                        ),
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "operation": {
                                    "type": "string",
                                    "enum": ["find", "aggregate"],
                                    "description": "Mongo read operation to execute",
                                },
                                "filter": {
                                    "type": "object",
                                    "description": "Mongo find filter object (for operation=find)",
                                },
                                "projection": {
                                    "type": "object",
                                    "description": "Mongo projection object (for operation=find)",
                                },
                                "sort": {
                                    "type": "object",
                                    "description": "Mongo sort object with 1 or -1 (for operation=find)",
                                },
                                "pipeline": {
                                    "type": "array",
                                    "description": "Mongo aggregation pipeline (for operation=aggregate)",
                                },
                                "limit": {
                                    "type": "integer",
                                    "description": "Maximum rows to return (1-250)",
                                },
                                "caption": {
                                    "type": "string",
                                    "description": "Very short progress update in first person (4-8 words)",
                                },
                            },
                            "required": ["operation", "caption"],
                        },
                    },
                }
            ]

            system_prompt = (
                "You are a data assistant over a MongoDB collection. "
                "Always use tool calls to fetch data before answering. "
                "Use only read-only Mongo operations (find or aggregate). Never write to DB. "
                f"Always query the '{MONGO_COLLECTION_NAME}' collection. "
                "For each run_mongo_query tool call, provide a very short plain-English caption "
                "describing what you are doing right now for end users. "
                "Caption rules: 4-10 words, no query syntax, no collection names, no jargon. "
                "Good: \"Comparing top active models\". "
                "Use the provided schema markdown to decide field paths and arrays. "
                "Prefer id over _id where possible. "
                "Avoid schema-discovery loops. "
                "After you have enough data, stop calling tools and return the final answer. "
                "You are talking to a non-technical user so DO NOT include more technical details in the final answer. until and unless user asks for it. "
                "Explain the benchmarks and related terminology to a non-technical user in a concise and informative way, highlighting key insights from the data. "
                "If user haven't mentioned specific providers or models, provide a comparative analysis of the most popular models in the database, focusing on their performance across various benchmarks. "
                "There are some special purpose models e.g.: gpt-5-codex which for code-related questions, so DO NOT recommand for any general purpose questions. "
            )

            messages: list[dict[str, Any]] = [
                {"role": "system", "content": system_prompt},
                {"role": "system", "content": f"Schema:\n{schema_md}"},
            ]
            for history_msg in history or []:
                if not history_msg.get("role") or history_msg.get("content") is None:
                    continue
                messages.append(
                    {"role": history_msg["role"], "content": history_msg["content"]}
                )
            messages.append({"role": "user", "content": question})

            use_model = model or DEFAULT_SQL_AGENT_MODEL
            yield _sse_event("start", {"status": "started", "model": use_model})
            yield _sse_event("status", {"message": "Understanding your question"})

            headers = {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            }

            timeout = httpx.Timeout(120.0, read=120.0, connect=30.0)
            async with httpx.AsyncClient(timeout=timeout) as client:
                for iteration in range(SQL_AGENT_MAX_ITERATIONS):
                    logger.info(
                        "Mongo agent iteration=%s messages=%s",
                        iteration + 1,
                        len(messages),
                    )
                    payload = {
                        "model": use_model,
                        "messages": messages,
                        "tools": tools,
                        "tool_choice": "auto",
                        "stream": True,
                    }

                    stream_success = False
                    for attempt in range(OPENROUTER_STREAM_RETRIES):
                        logger.info(
                            "OpenRouter stream attempt=%s/%s iteration=%s",
                            attempt + 1,
                            OPENROUTER_STREAM_RETRIES,
                            iteration + 1,
                        )
                        try:
                            attempt_content_parts: list[str] = []
                            attempt_tool_calls_acc: dict[int, dict[str, Any]] = {}
                            attempt_role = "assistant"
                            async with client.stream(
                                "POST", OPENROUTER_URL, headers=headers, json=payload
                            ) as response:
                                if response.status_code >= 400:
                                    resp_text = await response.aread()
                                    logger.error(
                                        "OpenRouter error status=%s body=%s",
                                        response.status_code,
                                        resp_text.decode("utf-8", errors="ignore"),
                                    )
                                    yield _sse_event(
                                        "error",
                                        {"message": "Model provider request failed"},
                                    )
                                    yield _sse_event("done", {"status": "failed"})
                                    return

                                async for line in response.aiter_lines():
                                    if not line or not line.startswith("data: "):
                                        continue

                                    data_str = line[len("data: ") :]
                                    if data_str.strip() == "[DONE]":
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

                                    text_piece = delta.get("content") or ""
                                    if text_piece:
                                        attempt_content_parts.append(text_piece)
                                        yield _sse_event("token", {"text": text_piece})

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
                            content_parts = attempt_content_parts
                            tool_calls_acc = attempt_tool_calls_acc
                            role = attempt_role
                            stream_success = True
                            logger.info(
                                "OpenRouter stream success iteration=%s text_chars=%s tool_call_slots=%s",
                                iteration + 1,
                                len("".join(content_parts)),
                                len(tool_calls_acc),
                            )
                            break
                        except (httpx.ReadError, httpx.TransportError, httpx.TimeoutException):
                            logger.warning(
                                "OpenRouter stream transport error on attempt %s/%s",
                                attempt + 1,
                                OPENROUTER_STREAM_RETRIES,
                            )
                            if attempt < OPENROUTER_STREAM_RETRIES - 1:
                                yield _sse_event(
                                    "status",
                                    {"message": "Connection hiccup, retrying stream"},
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
                        "Assistant message iteration=%s tool_calls=%s content_preview=%s",
                        iteration + 1,
                        len(tool_calls),
                        _truncate((assistant_message.get("content") or "").strip(), 220),
                    )

                    if not tool_calls:
                        final_text = assistant_message.get("content") or ""
                        logger.info(
                            "Mongo agent final answer iteration=%s preview=%s",
                            iteration + 1,
                            _truncate(final_text.strip(), 280),
                        )
                        yield _sse_event("final", {"text": final_text})
                        yield _sse_event("done", {"status": "completed"})
                        return

                    for tool_call in tool_calls:
                        function_info = tool_call.get("function") or {}
                        if function_info.get("name") != "run_mongo_query":
                            continue

                        try:
                            fn_args = json.loads(function_info.get("arguments", "{}"))
                        except json.JSONDecodeError:
                            fn_args = {}

                        caption = _tool_caption_from_args(fn_args)
                        operation = str(fn_args.get("operation", "")).strip().lower()
                        logger.info(
                            "Tool call iteration=%s tool=%s caption=%s operation=%s args=%s",
                            iteration + 1,
                            function_info.get("name"),
                            _truncate(caption, 120),
                            operation,
                            _truncate(json.dumps(fn_args), 500),
                        )
                        yield _sse_event(
                            "tool_start",
                            {
                                "tool": "run_mongo_query",
                                "caption": caption,
                                "iteration": iteration + 1,
                            },
                        )

                        result = await _run_mongo_query(fn_args)

                        if "error" in result:
                            logger.warning(
                                "Tool result error iteration=%s caption=%s error=%s",
                                iteration + 1,
                                _truncate(caption, 120),
                                result.get("error"),
                            )
                            yield _sse_event(
                                "tool_result",
                                {
                                    "tool": "run_mongo_query",
                                    "caption": caption,
                                    "status": "error",
                                },
                            )
                        else:
                            logger.info(
                                "Tool result ok iteration=%s caption=%s rows=%s truncated=%s",
                                iteration + 1,
                                _truncate(caption, 120),
                                len(result.get("rows", [])),
                                bool(result.get("truncated")),
                            )
                            yield _sse_event(
                                "tool_result",
                                {
                                    "tool": "run_mongo_query",
                                    "caption": caption,
                                    "status": "ok",
                                    "row_count": len(result.get("rows", [])),
                                    "truncated": bool(result.get("truncated")),
                                },
                            )

                        messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tool_call.get("id"),
                                "content": json.dumps(result),
                            }
                        )

                    yield _sse_event("status", {"message": "Preparing final answer"})

            logger.warning("Mongo agent reached max iterations without final answer")
            yield _sse_event(
                "error", {"message": "Max iterations reached without a final answer"}
            )
            yield _sse_event("done", {"status": "failed"})
        except Exception:
            logger.exception("Unhandled exception in Mongo agent stream")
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
