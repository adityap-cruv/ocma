import json
import re

import httpx
import pytest

from main import app
from app.routes.capability import services as capability_services
from app.routes.repositories import services as repositories_services
from src.category.enums import CapabilityCategoryType


class FakeInsertResult:
    def __init__(self, inserted_id: str):
        self.inserted_id = inserted_id


class FakeCollection:
    def __init__(self, prefix: str, initial_docs: list[dict] | None = None):
        self.prefix = prefix
        self.docs = list(initial_docs or [])
        self.indexes: list[tuple[list[tuple[str, int]], bool]] = []

    async def create_index(self, spec, unique: bool = False):
        self.indexes.append((list(spec), unique))

    async def find_one(self, query: dict):
        for doc in self.docs:
            if _matches_query(doc, query):
                return dict(doc)
        return None

    def find(self, query: dict | None = None, projection: dict | None = None):
        query = query or {}
        projection = projection or {}
        matched = [dict(doc) for doc in self.docs if _matches_query(doc, query)]
        return FakeCursor(matched, projection)

    async def update_one(self, query: dict, update: dict, upsert: bool = False, array_filters=None):
        for index, doc in enumerate(self.docs):
            if _matches_query(doc, query):
                updated = dict(doc)
                for key, value in (update.get("$set") or {}).items():
                    updated[key] = value
                for key, value in (update.get("$setOnInsert") or {}).items():
                    updated.setdefault(key, value)
                self.docs[index] = updated
                return

        if upsert:
            inserted = {}
            for key, value in query.items():
                if not isinstance(value, dict):
                    inserted[key] = value
            for key, value in (update.get("$setOnInsert") or {}).items():
                inserted[key] = value
            for key, value in (update.get("$set") or {}).items():
                inserted[key] = value
            inserted["_id"] = f"{self.prefix}-{len(self.docs) + 1}"
            self.docs.append(inserted)
            return


class FakeCursor:
    def __init__(self, docs: list[dict], projection: dict):
        self.docs = docs
        self.projection = projection

    def sort(self, field: str, direction: int):
        reverse = direction == -1
        self.docs = sorted(self.docs, key=lambda doc: doc.get(field), reverse=reverse)
        return self

    async def to_list(self, length: int):
        docs = self.docs[:length]
        if not self.projection:
            return [dict(doc) for doc in docs]

        projected_docs: list[dict] = []
        for doc in docs:
            projected = {}
            for key, include in self.projection.items():
                if key == "_id" and include == 0:
                    continue
                if include:
                    projected[key] = doc.get(key)
            projected_docs.append(projected)
        return projected_docs

def _matches_query(document: dict, query: dict) -> bool:
    for key, value in query.items():
        doc_value = document.get(key)
        if isinstance(value, dict) and "$regex" in value:
            flags = re.IGNORECASE if "i" in value.get("$options", "") else 0
            if re.fullmatch(value["$regex"], str(doc_value or ""), flags) is None:
                return False
        elif isinstance(value, dict) and "$exists" in value:
            exists = key in document and document.get(key) not in (None, "")
            if bool(value["$exists"]) != exists:
                return False
            if "$ne" in value and document.get(key) == value["$ne"]:
                return False
        elif doc_value != value:
            return False
    return True


class FakeDB:
    def __init__(
        self,
        *,
        capability_category_docs: list[dict] | None = None,
        capability_subcategory_docs: list[dict] | None = None,
        llm_model_docs: list[dict] | None = None,
        octo_head_docs: list[dict] | None = None,
    ):
        self.db = object()
        self.capability_category = FakeCollection(
            "category", capability_category_docs
        )
        self.capability_subcategory = FakeCollection(
            "subcategory", capability_subcategory_docs
        )
        self.agent = FakeCollection("agent")
        self.capability = FakeCollection("capability")
        self.llm_models = FakeCollection(
            "llm-model",
            llm_model_docs
            or [
                {"_id": "llm-model-1", "id": "openai/gpt-4o"},
                {"_id": "llm-model-2", "id": "openai/gpt-4o-mini"},
            ],
        )
        self.octo_head = FakeCollection("octo-head", octo_head_docs)

    async def _insert_one(self, coll: FakeCollection, document: dict):
        stored = dict(document)
        stored["_id"] = f"{coll.prefix}-{len(coll.docs) + 1}"
        coll.docs.append(stored)
        return FakeInsertResult(stored["_id"])

    async def _update_one(self, coll: FakeCollection, filter: dict, update: dict, upsert: bool = False, array_filters=None):
        return await coll.update_one(filter, update, upsert=upsert, array_filters=array_filters)


class FakeResponse:
    def __init__(self, body: dict, status_code: int = 200):
        self._body = body
        self.status_code = status_code
        self.text = json.dumps(body)

    def json(self):
        return self._body


class FakeBinaryResponse:
    def __init__(self, content: bytes, status_code: int = 200, headers: dict | None = None):
        self.content = content
        self.status_code = status_code
        self.headers = headers or {}


class FakeStreamResponse(FakeResponse):
    def __init__(self, chunks: list[dict], status_code: int = 200):
        super().__init__({"chunks": chunks}, status_code=status_code)
        self.chunks = chunks

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def aread(self):
        return self.text.encode("utf-8")

    async def aiter_lines(self):
        for chunk in self.chunks:
            yield f"data: {json.dumps(chunk)}"
        yield "data: [DONE]"


class FakeOpenRouterClient:
    def __init__(self, responses: list[FakeResponse] | None = None, streams: list[FakeStreamResponse] | None = None, *args, **kwargs):
        self.responses = responses
        self.streams = streams or []

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def post(self, *args, **kwargs):
        if not self.responses:
            raise AssertionError("No fake OpenRouter responses remaining")
        return self.responses.pop(0)

    def stream(self, *args, **kwargs):
        if not self.streams:
            raise AssertionError("No fake OpenRouter streams remaining")
        return self.streams.pop(0)


def _parse_sse_events(raw_text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for chunk in raw_text.split("\n\n"):
        if not chunk.strip():
            continue
        event = "message"
        data_text = ""
        for line in chunk.splitlines():
            if line.startswith("event:"):
                event = line[len("event:") :].strip()
            elif line.startswith("data:"):
                data_text += line[len("data:") :].strip()
        if data_text:
            events.append((event, json.loads(data_text)))
    return events


@pytest.mark.asyncio
async def test_generate_draft_uses_model_lookup_tool(monkeypatch):
    fake_db = FakeDB()
    monkeypatch.setattr(capability_services, "db", fake_db)
    streams = [
        FakeStreamResponse(
            [{
                "choices": [
                    {
                        "delta": {
                            "role": "assistant",
                            "reasoning": "I should pick the agent model first.",
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "tool-1",
                                    "type": "function",
                                    "function": {
                                        "name": "ai_model_lookup",
                                        "arguments": json.dumps(
                                            {
                                                "question": (
                                                    "Recommend a multimodal planning model "
                                                    "for a text input to text output strategy agent."
                                                )
                                            }
                                        ),
                                    },
                                }
                            ],
                        }
                    }
                ]
            }]
        ),
        FakeStreamResponse(
            [{
                "choices": [
                    {
                        "delta": {
                            "role": "assistant",
                            "reasoning": "Now I should render the final draft.",
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "tool-2",
                                    "type": "function",
                                    "function": {
                                        "name": "render_capability",
                                        "arguments": json.dumps(
                                            {
                                                "rough_json": json.dumps(
                                                    {
                                                        "title": "Video Repurposing Planner",
                                                        "description": "Plans how creators can turn long videos into short clips.",
                                                        "task": "repurpose",
                                                        "sub_task": "clip planning",
                                                        "goal": "audience growth",
                                                        "sub_goal": "short reach",
                                                        "agent_orchestration_prompt": (
                                                            "The intake strategist receives the user's request first, "
                                                            "then hands a structured brief to downstream production agents. "
                                                            "The workflow is complete when the user receives a clear clip plan."
                                                        ),
                                                        "agents": [
                                                            {
                                                                "name": "Intake Strategist",
                                                                "description": "Clarifies user goals and builds the execution brief.",
                                                                "modality": "text->text",
                                                                "system_prompt": "Clarify the request and produce a concise clip strategy brief.",
                                                                "llm_model": "openai/gpt-4o",
                                                            }
                                                        ],
                                                    }
                                                )
                                            }
                                        ),
                                    },
                                }
                            ],
                        },
                    }
                ]
            }]
        ),
    ]

    async def fake_lookup(
        question: str,
        event_callback=None,
        overall_deadline=None,
        debug_trace_id=None,
    ):
        assert "Recommend" in question
        if event_callback:
            await event_callback(
                "tool_start",
                {
                    "tool": "run_mongo_query",
                    "caption": "I'm checking model benchmarks",
                    "iteration": 1,
                },
            )
            await event_callback(
                "tool_result",
                {
                    "tool": "run_mongo_query",
                    "caption": "I'm checking model benchmarks",
                    "status": "ok",
                    "row_count": 3,
                    "truncated": False,
                },
            )
        return {
            "primary_model": "openai/gpt-4o",
            "recommendation": "PRIMARY_MODEL=openai/gpt-4o",
        }

    async def fake_render(
        rough_json: str,
        overall_deadline=None,
        debug_trace_id=None,
    ):
        payload = json.loads(rough_json)
        return capability_services.CapabilityGenerationResponse.model_validate(payload)

    monkeypatch.setattr(capability_services, "_lookup_ai_model", fake_lookup)
    monkeypatch.setattr(capability_services, "_render_capability_draft", fake_render)
    original_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        capability_services.httpx,
        "AsyncClient",
        lambda *args, **kwargs: (
            original_async_client(*args, **kwargs)
            if kwargs.get("transport") is not None
            else FakeOpenRouterClient(streams=streams, *args, **kwargs)
        ),
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://testserver",
    ) as client:
        response = await client.post(
            "/capabilities/generate-draft",
            json={
                "prompt": "Help creators turn long videos into short clips",
                "model": "openai/gpt-oss-120b",
            },
        )

    assert response.status_code == 200
    events = _parse_sse_events(response.text)
    reasoning_events = [data for event, data in events if event == "reasoning"]
    child_tool_start_events = [
        data
        for event, data in events
        if event == "tool_start" and data.get("source") == "child"
    ]
    child_tool_result_events = [
        data
        for event, data in events
        if event == "tool_result" and data.get("source") == "child"
    ]
    parent_tool_result_events = [
        data
        for event, data in events
        if event == "tool_result" and data.get("source") == "parent"
    ]
    final_events = [data for event, data in events if event == "final"]
    assert reasoning_events
    assert "pick the agent model" in reasoning_events[0]["text"]
    assert child_tool_start_events[0]["parent_tool"] == "ai_model_lookup"
    assert child_tool_start_events[0]["child_agent"] == "model_selection"
    assert child_tool_result_events[0]["tool"] == "run_mongo_query"
    assert any(
        event["tool"] == "render_capability" and event["draft"]["title"] == "Video Repurposing Planner"
        for event in parent_tool_result_events
    )
    assert final_events[0]["draft"]["title"] == "Video Repurposing Planner"
    assert final_events[0]["draft"]["agents"][0]["llm_model"] == "openai/gpt-4o"


@pytest.mark.asyncio
async def test_generate_draft_rejects_unknown_agent_model_ids_and_allows_decline(
    monkeypatch,
):
    fake_db = FakeDB(llm_model_docs=[{"_id": "llm-model-1", "id": "openai/gpt-4o"}])
    monkeypatch.setattr(capability_services, "db", fake_db)
    streams = [
        FakeStreamResponse(
            [{
                "choices": [
                    {
                        "delta": {
                            "role": "assistant",
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "tool-1",
                                    "type": "function",
                                    "function": {
                                        "name": "ai_model_lookup",
                                        "arguments": json.dumps(
                                            {
                                                "question": (
                                                    "Find the best model for a clip-planning "
                                                    "strategy agent."
                                                )
                                            }
                                        ),
                                    },
                                }
                            ],
                        }
                    }
                ]
            }]
        ),
        FakeStreamResponse(
            [{
                "choices": [
                    {
                        "delta": {
                            "role": "assistant",
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "tool-2",
                                    "type": "function",
                                    "function": {
                                        "name": "render_capability",
                                        "arguments": json.dumps(
                                            {
                                                "rough_json": json.dumps(
                                                    {
                                                        "title": "Video Repurposing Planner",
                                                        "description": "Plans short clips from long videos.",
                                                        "task": "repurpose",
                                                        "sub_task": "clip planning",
                                                        "goal": "audience growth",
                                                        "sub_goal": "short reach",
                                                        "agent_orchestration_prompt": (
                                                            "The planner agent receives the request first "
                                                            "and returns a clip strategy."
                                                        ),
                                                        "agents": [
                                                            {
                                                                "name": "Publishing Planner",
                                                                "description": "Turns requests into a clip plan.",
                                                                "modality": "text->text",
                                                                "system_prompt": "Produce a clip plan.",
                                                                "llm_model": "missing/model-id",
                                                            }
                                                        ],
                                                    }
                                                )
                                            }
                                        ),
                                    },
                                }
                            ],
                        }
                    }
                ]
            }]
        ),
        FakeStreamResponse(
            [{
                "choices": [
                    {
                        "delta": {
                            "role": "assistant",
                            "content": (
                                "I can't complete this capability request because I couldn't "
                                "match the planned agent to a real model id in the model catalog."
                            ),
                        }
                    }
                ]
            }]
        ),
    ]

    async def fake_lookup(
        question: str,
        event_callback=None,
        overall_deadline=None,
        debug_trace_id=None,
    ):
        return {
            "primary_model": "openai/gpt-4o",
            "recommendation": "PRIMARY_MODEL=openai/gpt-4o",
        }

    async def fake_render(
        rough_json: str,
        overall_deadline=None,
        debug_trace_id=None,
    ):
        payload = json.loads(rough_json)
        return capability_services.CapabilityGenerationResponse.model_validate(payload)

    monkeypatch.setattr(capability_services, "_lookup_ai_model", fake_lookup)
    monkeypatch.setattr(capability_services, "_render_capability_draft", fake_render)
    original_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        capability_services.httpx,
        "AsyncClient",
        lambda *args, **kwargs: (
            original_async_client(*args, **kwargs)
            if kwargs.get("transport") is not None
            else FakeOpenRouterClient(streams=streams, *args, **kwargs)
        ),
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://testserver",
    ) as client:
        response = await client.post(
            "/capabilities/generate-draft",
            json={
                "prompt": "Help creators turn long videos into short clips",
                "model": "openai/gpt-oss-120b",
            },
        )

    assert response.status_code == 200
    events = _parse_sse_events(response.text)
    parent_tool_error_events = [
        data
        for event, data in events
        if event == "tool_result"
        and data.get("source") == "parent"
        and data.get("status") == "error"
    ]
    final_events = [data for event, data in events if event == "final"]
    assert any(
        event["tool"] == "render_capability"
        and event["error"]
        == "capability draft referenced llm_model values not found in ai-model-filtered.id"
        and event["invalid_model_ids"] == ["missing/model-id"]
        for event in parent_tool_error_events
    )
    assert final_events[0]["response_type"] == "message"
    assert "couldn't match the planned agent to a real model id" in final_events[0]["message"]


@pytest.mark.asyncio
async def test_save_approved_creates_taxonomy_agents_and_capability(monkeypatch):
    fake_db = FakeDB()
    monkeypatch.setattr(capability_services, "db", fake_db)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://testserver",
    ) as client:
        response = await client.post(
            "/capabilities/save-approved",
            json={
                "brand_id": "brand-1",
                "created_by": "user-1",
                "capability": {
                    "title": "Video Repurposing Planner",
                    "description": "Plans how creators can turn long videos into short clips.",
                    "task": "repurpose",
                    "sub_task": "clip planning",
                    "goal": "audience growth",
                    "sub_goal": "short reach",
                    "agent_orchestration_prompt": "Agent one gathers requirements and then hands the brief to the execution path.",
                    "agents": [
                        {
                            "name": "Intake Strategist",
                            "description": "Clarifies user goals and produces an execution brief.",
                            "modality": "text->text",
                            "system_prompt": "Clarify the request and produce a concise clip strategy brief.",
                            "llm_model": "openai/gpt-4o",
                        },
                        {
                            "name": "Publishing Planner",
                            "description": "Turns the brief into a publishing sequence.",
                            "modality": "text->text",
                            "system_prompt": "Transform the brief into a publishing plan with priorities.",
                            "llm_model": "openai/gpt-4o-mini",
                        },
                    ],
                },
            },
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["task_category"]["reused"] is False
    assert payload["goal_category"]["reused"] is False
    assert len(payload["agents"]) == 2
    assert len(fake_db.capability_category.docs) == 2
    assert len(fake_db.capability_subcategory.docs) == 2
    assert len(fake_db.agent.docs) == 2
    assert len(fake_db.capability.docs) == 1
    assert len(fake_db.octo_head.docs) == 1
    saved_capability = fake_db.capability.docs[0]
    saved_octo_head = fake_db.octo_head.docs[0]
    assert saved_capability["task_category_id"] == payload["task_category"]["id"]
    assert saved_capability["task_subcategory_id"] == payload["task_subcategory"]["id"]
    assert saved_capability["goal_category_id"] == payload["goal_category"]["id"]
    assert saved_capability["goal_subcategory_id"] == payload["goal_subcategory"]["id"]
    assert saved_capability["agent_ids"] == [agent["id"] for agent in payload["agents"]]
    assert payload["octo_head"]["reused"] is False
    assert payload["octo_head"]["id"] == saved_octo_head["_id"]
    assert payload["octo_head"]["capability_ids"] == [payload["capability_id"]]
    assert saved_octo_head["brand_id"] == "brand-1"
    assert saved_octo_head["capability_ids"] == [payload["capability_id"]]


@pytest.mark.asyncio
async def test_save_approved_rejects_unknown_agent_model_ids(monkeypatch):
    fake_db = FakeDB(llm_model_docs=[{"_id": "llm-model-1", "id": "openai/gpt-4o"}])
    monkeypatch.setattr(capability_services, "db", fake_db)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://testserver",
    ) as client:
        response = await client.post(
            "/capabilities/save-approved",
            json={
                "brand_id": "brand-1",
                "created_by": "user-1",
                "capability": {
                    "title": "Video Repurposing Planner",
                    "description": "Plans how creators can turn long videos into short clips.",
                    "task": "repurpose",
                    "sub_task": "clip planning",
                    "goal": "audience growth",
                    "sub_goal": "short reach",
                    "agent_orchestration_prompt": "The planner agent receives the request first.",
                    "agents": [
                        {
                            "name": "Publishing Planner",
                            "description": "Turns the brief into a publishing sequence.",
                            "modality": "text->text",
                            "system_prompt": "Transform the brief into a publishing plan.",
                            "llm_model": "missing/model-id",
                        }
                    ],
                },
            },
        )

    assert response.status_code == 422
    assert "missing/model-id" in response.json()["detail"]


@pytest.mark.asyncio
async def test_save_approved_reuses_existing_taxonomy(monkeypatch):
    fake_db = FakeDB(
        capability_category_docs=[
            {
                "_id": "category-1",
                "brand_id": "brand-1",
                "type": CapabilityCategoryType.TASK,
                "title": "Repurpose",
            },
            {
                "_id": "category-2",
                "brand_id": "brand-1",
                "type": CapabilityCategoryType.GOAL,
                "title": "Audience Growth",
            },
        ],
        capability_subcategory_docs=[
            {
                "_id": "subcategory-1",
                "brand_id": "brand-1",
                "category_id": "category-1",
                "title": "Clip Planning",
            },
            {
                "_id": "subcategory-2",
                "brand_id": "brand-1",
                "category_id": "category-2",
                "title": "Short Reach",
            },
        ],
        octo_head_docs=[
            {
                "_id": "octo-head-1",
                "brand_id": "brand-1",
                "created_by": "user-1",
                "created_at": "2025-01-01T00:00:00",
                "updated_at": "2025-01-01T00:00:00",
                "title": "Brand Octo Head",
                "capability_ids": ["capability-existing"],
                "system_prompt": None,
            }
        ],
    )
    monkeypatch.setattr(capability_services, "db", fake_db)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://testserver",
    ) as client:
        response = await client.post(
            "/capabilities/save-approved",
            json={
                "brand_id": "brand-1",
                "created_by": "user-1",
                "capability": {
                    "title": "Video Repurposing Planner",
                    "description": "Plans how creators can turn long videos into short clips.",
                    "task": " repurpose ",
                    "sub_task": "clip planning",
                    "goal": "audience growth",
                    "sub_goal": "short reach",
                    "agent_orchestration_prompt": "Agent one gathers requirements and then hands the brief to the execution path.",
                    "agents": [
                        {
                            "name": "Intake Strategist",
                            "description": "Clarifies user goals and produces an execution brief.",
                            "modality": "text->text",
                            "system_prompt": "Clarify the request and produce a concise clip strategy brief.",
                            "llm_model": "openai/gpt-4o",
                        }
                    ],
                },
            },
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["task_category"]["reused"] is True
    assert payload["task_subcategory"]["reused"] is True
    assert payload["goal_category"]["reused"] is True
    assert payload["goal_subcategory"]["reused"] is True
    assert len(fake_db.capability_category.docs) == 2
    assert len(fake_db.capability_subcategory.docs) == 2
    assert len(fake_db.agent.docs) == 1
    assert len(fake_db.capability.docs) == 1
    assert len(fake_db.octo_head.docs) == 1
    assert payload["octo_head"]["reused"] is True
    assert payload["octo_head"]["id"] == "octo-head-1"
    assert fake_db.octo_head.docs[0]["capability_ids"] == [
        "capability-existing",
        payload["capability_id"],
    ]


@pytest.mark.asyncio
async def test_save_approved_reuses_taxonomy_case_insensitively_and_backfills_normalized_titles(
    monkeypatch,
):
    fake_db = FakeDB(
        capability_category_docs=[
            {
                "_id": "category-1",
                "brand_id": "brand-1",
                "type": CapabilityCategoryType.TASK,
                "title": "Repurpose",
            },
            {
                "_id": "category-2",
                "brand_id": "brand-1",
                "type": CapabilityCategoryType.GOAL,
                "title": "Audience Growth",
            },
        ],
        capability_subcategory_docs=[
            {
                "_id": "subcategory-1",
                "brand_id": "brand-1",
                "category_id": "category-1",
                "title": "Clip Planning",
            },
            {
                "_id": "subcategory-2",
                "brand_id": "brand-1",
                "category_id": "category-2",
                "title": "Short Reach",
            },
        ],
    )
    monkeypatch.setattr(capability_services, "db", fake_db)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://testserver",
    ) as client:
        response = await client.post(
            "/capabilities/save-approved",
            json={
                "brand_id": "brand-1",
                "created_by": "user-1",
                "capability": {
                    "title": "Case Reuse Capability",
                    "description": "Checks taxonomy reuse.",
                    "task": "rePURPose",
                    "sub_task": "CLIP planning",
                    "goal": "AUDIENCE growth",
                    "sub_goal": "short REACH",
                    "agent_orchestration_prompt": "Single agent handles the flow.",
                    "agents": [
                        {
                            "name": "Planner",
                            "description": "Plans the work.",
                            "modality": "text->text",
                            "system_prompt": "Plan the work.",
                            "llm_model": "openai/gpt-4o-mini",
                        }
                    ],
                },
            },
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["task_category"]["reused"] is True
    assert payload["task_subcategory"]["reused"] is True
    assert payload["goal_category"]["reused"] is True
    assert payload["goal_subcategory"]["reused"] is True
    assert len(fake_db.capability_category.docs) == 2
    assert len(fake_db.capability_subcategory.docs) == 2
    assert fake_db.capability_category.docs[0]["normalized_title"] == "repurpose"
    assert fake_db.capability_category.docs[1]["normalized_title"] == "audience growth"
    assert fake_db.capability_subcategory.docs[0]["normalized_title"] == "clip planning"
    assert fake_db.capability_subcategory.docs[1]["normalized_title"] == "short reach"


@pytest.mark.asyncio
async def test_filter_capabilities_maps_current_capability_shape(monkeypatch):
    fake_db = FakeDB()
    fake_db.capability.docs = [
        {
            "_id": "capability-1",
            "brand_id": "brand-1",
            "created_by": "user-1",
            "created_at": "2025-01-01T00:00:00",
            "updated_at": "2025-01-02T00:00:00",
            "title": "Image-to-Kids Story",
            "description": "Generate a story from an image.",
            "task_category_id": "task-1",
            "task_subcategory_id": "task-sub-1",
            "goal_category_id": "goal-1",
            "goal_subcategory_id": "goal-sub-1",
            "agent_orchestration_prompt": "One agent handles the full flow.",
            "preview_assets": [],
            "agent_ids": ["agent-1"],
            "contributing_user_ids": ["user-a", "user-b"],
            "contributing_community_ids": ["community-a"],
        },
        {
            "_id": "capability-2",
            "brand_id": "brand-2",
            "created_by": "user-2",
            "created_at": "2025-01-03T00:00:00",
            "updated_at": "2025-01-04T00:00:00",
            "title": "Clip Planner",
            "description": "Plan short clips from long videos.",
            "task_category_id": "task-2",
            "task_subcategory_id": "task-sub-2",
            "goal_category_id": "",
            "goal_subcategory_id": "",
            "agent_orchestration_prompt": "Planner agent returns a clip sequence.",
            "preview_assets": [],
            "agent_ids": ["agent-2", "agent-3"],
            "contributing_user_ids": [],
            "contributing_community_ids": ["community-b", "community-c"],
        },
    ]
    fake_db.octo_head.docs = [
        {
            "_id": "octo-head-1",
            "brand_id": "brand-octo",
            "created_by": "user-octo",
            "created_at": "2025-01-01T00:00:00",
            "updated_at": "2025-01-01T00:00:00",
            "title": "Brand Octo Head",
            "capability_ids": ["capability-1"],
            "system_prompt": None,
        }
    ]
    monkeypatch.setattr(capability_services, "db", fake_db)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://testserver",
    ) as client:
        response = await client.get(
            "/capabilities/filter",
            params={
                "owner": "brand-1",
                "min_agents": 1,
                "max_agents": 1,
                "category": "goal",
                "octo_head_brand_id": "brand-octo",
                "sort_by": "agents",
                "sort_order": "desc",
            },
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 1
    assert payload["capabilities"][0]["id"] == "capability-1"
    assert payload["capabilities"][0]["title"] == "Image-to-Kids Story"
    assert payload["capabilities"][0]["owner"] == "brand-1"
    assert payload["capabilities"][0]["agents"] == 1
    assert payload["capabilities"][0]["collab_communities"] == 1
    assert payload["capabilities"][0]["knowledge_contributors"] == 2
    assert payload["capabilities"][0]["task_category_id"] == "task-1"
    assert payload["capabilities"][0]["task_subcategory_id"] == "task-sub-1"
    assert payload["capabilities"][0]["goal_category_id"] == "goal-1"
    assert payload["capabilities"][0]["goal_subcategory_id"] == "goal-sub-1"
    assert "categories" not in payload["capabilities"][0]
    assert payload["capabilities"][0]["is_added"] is True


@pytest.mark.asyncio
async def test_filter_capabilities_supports_exact_category_id_filters(monkeypatch):
    fake_db = FakeDB()
    fake_db.capability.docs = [
        {
            "_id": "capability-1",
            "brand_id": "brand-1",
            "created_by": "user-1",
            "created_at": "2025-01-01T00:00:00",
            "updated_at": "2025-01-02T00:00:00",
            "title": "Image-to-Kids Story",
            "description": "Generate a story from an image.",
            "task_category_id": "task-1",
            "task_subcategory_id": "task-sub-1",
            "goal_category_id": "goal-1",
            "goal_subcategory_id": "goal-sub-1",
            "agent_orchestration_prompt": "One agent handles the flow.",
            "preview_assets": [],
            "agent_ids": ["agent-1"],
            "contributing_user_ids": [],
            "contributing_community_ids": [],
        },
        {
            "_id": "capability-2",
            "brand_id": "brand-1",
            "created_by": "user-1",
            "created_at": "2025-01-03T00:00:00",
            "updated_at": "2025-01-04T00:00:00",
            "title": "Clip Planner",
            "description": "Plan short clips from long videos.",
            "task_category_id": "task-2",
            "task_subcategory_id": "task-sub-2",
            "goal_category_id": "goal-1",
            "goal_subcategory_id": "goal-sub-2",
            "agent_orchestration_prompt": "Planner agent returns a clip sequence.",
            "preview_assets": [],
            "agent_ids": ["agent-2"],
            "contributing_user_ids": [],
            "contributing_community_ids": [],
        },
    ]
    monkeypatch.setattr(capability_services, "db", fake_db)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://testserver",
    ) as client:
        response = await client.get(
            "/capabilities/filter",
            params={
                "owner": "brand-1",
                "task_category_id": "task-2",
                "goal_category_id": "goal-1",
            },
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 1
    assert payload["capabilities"][0]["id"] == "capability-2"
    assert payload["capabilities"][0]["title"] == "Clip Planner"


@pytest.mark.asyncio
async def test_filter_capabilities_supports_exact_subcategory_id_filters(monkeypatch):
    fake_db = FakeDB()
    fake_db.capability.docs = [
        {
            "_id": "capability-1",
            "brand_id": "brand-1",
            "created_by": "user-1",
            "created_at": "2025-01-01T00:00:00",
            "updated_at": "2025-01-02T00:00:00",
            "title": "Image-to-Kids Story",
            "description": "Generate a story from an image.",
            "task_category_id": "task-1",
            "task_subcategory_id": "task-sub-1",
            "goal_category_id": "goal-1",
            "goal_subcategory_id": "goal-sub-1",
            "agent_orchestration_prompt": "One agent handles the flow.",
            "preview_assets": [],
            "agent_ids": ["agent-1"],
            "contributing_user_ids": [],
            "contributing_community_ids": [],
        },
        {
            "_id": "capability-2",
            "brand_id": "brand-1",
            "created_by": "user-1",
            "created_at": "2025-01-03T00:00:00",
            "updated_at": "2025-01-04T00:00:00",
            "title": "Clip Planner",
            "description": "Plan short clips from long videos.",
            "task_category_id": "task-1",
            "task_subcategory_id": "task-sub-2",
            "goal_category_id": "goal-1",
            "goal_subcategory_id": "goal-sub-2",
            "agent_orchestration_prompt": "Planner agent returns a clip sequence.",
            "preview_assets": [],
            "agent_ids": ["agent-2"],
            "contributing_user_ids": [],
            "contributing_community_ids": [],
        },
    ]
    monkeypatch.setattr(capability_services, "db", fake_db)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://testserver",
    ) as client:
        response = await client.get(
            "/capabilities/filter",
            params={
                "owner": "brand-1",
                "task_category_id": "task-1",
                "task_subcategory_id": "task-sub-2",
                "goal_category_id": "goal-1",
                "goal_subcategory_id": "goal-sub-2",
            },
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 1
    assert payload["capabilities"][0]["id"] == "capability-2"
    assert payload["capabilities"][0]["title"] == "Clip Planner"


@pytest.mark.asyncio
async def test_get_capability_edit_page_returns_selected_and_suggestions(monkeypatch):
    fake_db = FakeDB()
    fake_db.agent.docs = [
        {"_id": "agent-1", "brand_id": "brand-1", "name": "Content Strategist"},
        {"_id": "agent-2", "brand_id": "brand-1", "name": "Publishing Planner"},
    ]
    fake_db.capability.docs = [
        {
            "_id": "capability-1",
            "brand_id": "brand-1",
            "created_by": "user-1",
            "created_at": "2025-01-01T00:00:00",
            "updated_at": "2025-01-02T00:00:00",
            "title": "Dealer Video Generator",
            "description": "Create listing videos from car photos and metadata.",
            "task_category_id": "task-1",
            "task_subcategory_id": "task-sub-1",
            "goal_category_id": "goal-1",
            "goal_subcategory_id": "goal-sub-1",
            "agent_orchestration_prompt": "One agent handles the full flow.",
            "preview_assets": [],
            "agent_ids": ["agent-1"],
            "agent_names": ["Content Strategist"],
            "contributing_user_ids": ["user-john"],
            "knowledge_contributor_names": ["@john.doe"],
            "contributing_community_ids": ["community-hub"],
            "collab_community_names": ["Business Hub"],
            "likes": 1800,
            "followings": 1100000,
            "domains": 5000000,
        },
        {
            "_id": "capability-2",
            "brand_id": "brand-1",
            "created_by": "user-1",
            "created_at": "2025-01-03T00:00:00",
            "updated_at": "2025-01-04T00:00:00",
            "title": "Secondary Capability",
            "description": "Extra data source for suggestions.",
            "task_category_id": "task-2",
            "task_subcategory_id": "task-sub-2",
            "goal_category_id": "goal-2",
            "goal_subcategory_id": "goal-sub-2",
            "agent_orchestration_prompt": "Secondary.",
            "preview_assets": [],
            "agent_ids": [],
            "contributing_user_ids": ["user-david"],
            "knowledge_contributor_names": ["@david"],
            "contributing_community_ids": ["community-daily"],
            "collab_community_names": ["The Daily"],
        },
    ]
    monkeypatch.setattr(capability_services, "db", fake_db)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/capabilities/capability-1/edit-page")

    assert response.status_code == 200
    payload = response.json()
    assert payload["capability"]["id"] == "capability-1"
    assert payload["capability"]["title"] == "Dealer Video Generator"
    assert payload["capability"]["agents"] == [
        {"id": "agent-1", "name": "Content Strategist"}
    ]
    assert payload["capability"]["collab_communities"] == [
        {"id": "community-hub", "name": "Business Hub"}
    ]
    assert payload["capability"]["knowledge_contributors"] == [
        {"id": "user-john", "name": "@john.doe"}
    ]
    assert {"id": "agent-2", "name": "Publishing Planner"} in payload["suggestions"]["agents"]
    assert {"id": "community-daily", "name": "The Daily"} in payload["suggestions"]["collab_communities"]
    assert {"id": "user-david", "name": "@david"} in payload["suggestions"]["knowledge_contributors"]


@pytest.mark.asyncio
async def test_update_capability_edit_page_patches_document_and_returns_payload(monkeypatch):
    fake_db = FakeDB()
    fake_db.agent.docs = [
        {"_id": "agent-1", "brand_id": "brand-1", "name": "Content Strategist"},
        {"_id": "agent-2", "brand_id": "brand-1", "name": "Publishing Planner"},
    ]
    fake_db.capability.docs = [
        {
            "_id": "capability-1",
            "brand_id": "brand-1",
            "created_by": "user-1",
            "created_at": "2025-01-01T00:00:00",
            "updated_at": "2025-01-02T00:00:00",
            "title": "Old Title",
            "description": "Old description.",
            "task_category_id": "task-1",
            "task_subcategory_id": "task-sub-1",
            "goal_category_id": "goal-1",
            "goal_subcategory_id": "goal-sub-1",
            "agent_orchestration_prompt": "One agent handles the full flow.",
            "preview_assets": [],
            "agent_ids": ["agent-1"],
            "agent_names": ["Content Strategist"],
            "contributing_user_ids": [],
            "knowledge_contributor_names": [],
            "contributing_community_ids": [],
            "collab_community_names": [],
        }
    ]
    monkeypatch.setattr(capability_services, "db", fake_db)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.patch(
            "/capabilities/capability-1/edit-page",
            json={
                "title": "Generate Car Listing Videos for Dealers",
                "description": "Updated edit-page description.",
                "preview_assets": [
                    {
                        "media_url": "https://example.com/preview.mp4",
                        "mime_type": "video/mp4",
                        "order": 0,
                    }
                ],
                "agent_ids": ["agent-2"],
                "contributing_community_ids": ["community-hub"],
                "collab_community_names": ["Business Hub"],
                "contributing_user_ids": ["user-john"],
                "knowledge_contributor_names": ["@john.doe"],
            },
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["capability"]["title"] == "Generate Car Listing Videos for Dealers"
    assert payload["capability"]["description"] == "Updated edit-page description."
    assert payload["capability"]["agents"] == [
        {"id": "agent-2", "name": "Publishing Planner"}
    ]
    assert payload["capability"]["preview_assets"][0]["mime_type"] == "video/mp4"

    updated_doc = fake_db.capability.docs[0]
    assert updated_doc["agent_ids"] == ["agent-2"]
    assert updated_doc["agent_names"] == ["Publishing Planner"]
    assert updated_doc["contributing_community_ids"] == ["community-hub"]
    assert updated_doc["collab_community_names"] == ["Business Hub"]
    assert updated_doc["contributing_user_ids"] == ["user-john"]
    assert updated_doc["knowledge_contributor_names"] == ["@john.doe"]


@pytest.mark.asyncio
async def test_add_capability_to_octo_head_creates_when_missing(monkeypatch):
    fake_db = FakeDB()
    fake_db.capability.docs = [
        {
            "_id": "capability-1",
            "brand_id": "brand-1",
            "created_by": "user-1",
            "created_at": "2025-01-01T00:00:00",
            "updated_at": "2025-01-01T00:00:00",
            "title": "Image-to-Kids Story",
            "description": "Generate a story from an image.",
            "task_category_id": "task-1",
            "task_subcategory_id": "task-sub-1",
            "goal_category_id": "goal-1",
            "goal_subcategory_id": "goal-sub-1",
            "agent_orchestration_prompt": "One agent handles the flow.",
            "preview_assets": [],
            "agent_ids": ["agent-1"],
            "contributing_user_ids": [],
            "contributing_community_ids": [],
        }
    ]
    monkeypatch.setattr(capability_services, "db", fake_db)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.post(
            "/capabilities/octo-head/add",
            json={
                "brand_id": "brand-1",
                "capability_id": "capability-1",
                "created_by": "user-1",
            },
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["action"] == "added"
    assert payload["octo_head"]["reused"] is False
    assert payload["octo_head"]["capability_ids"] == ["capability-1"]
    assert fake_db.octo_head.docs[0]["brand_id"] == "brand-1"


@pytest.mark.asyncio
async def test_remove_capability_from_octo_head_updates_relation(monkeypatch):
    fake_db = FakeDB(
        octo_head_docs=[
            {
                "_id": "octo-head-1",
                "brand_id": "brand-1",
                "created_by": "user-1",
                "created_at": "2025-01-01T00:00:00",
                "updated_at": "2025-01-01T00:00:00",
                "title": "Brand Octo Head",
                "capability_ids": ["capability-1", "capability-2"],
                "system_prompt": None,
            }
        ]
    )
    monkeypatch.setattr(capability_services, "db", fake_db)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.post(
            "/capabilities/octo-head/remove",
            json={
                "brand_id": "brand-1",
                "capability_id": "capability-1",
            },
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["action"] == "removed"
    assert payload["octo_head"]["capability_ids"] == ["capability-2"]
    assert fake_db.octo_head.docs[0]["capability_ids"] == ["capability-2"]


@pytest.mark.asyncio
async def test_get_octo_head_for_brand_serializes_child_capabilities(monkeypatch):
    fake_db = FakeDB(
        capability_category_docs=[
            {
                "_id": "task-1",
                "brand_id": "brand-1",
                "title": "Creation",
                "type": CapabilityCategoryType.TASK,
            },
            {
                "_id": "task-2",
                "brand_id": "brand-1",
                "title": "Planning",
                "type": CapabilityCategoryType.TASK,
            },
            {
                "_id": "goal-1",
                "brand_id": "brand-1",
                "title": "Growth",
                "type": CapabilityCategoryType.GOAL,
            },
        ],
        capability_subcategory_docs=[
            {
                "_id": "task-sub-1",
                "brand_id": "brand-1",
                "title": "Storytelling",
                "category_id": "task-1",
            },
            {
                "_id": "task-sub-2",
                "brand_id": "brand-1",
                "title": "Clip Selection",
                "category_id": "task-2",
            },
            {
                "_id": "goal-sub-1",
                "brand_id": "brand-1",
                "title": "Audience Reach",
                "category_id": "goal-1",
            },
        ],
        llm_model_docs=[
            {
                "_id": "llm-model-1",
                "id": "openai/gpt-4o",
                "base": {
                    "id": "openai/gpt-4o",
                    "canonical_slug": "openai/gpt-4o",
                    "name": "GPT-4o",
                    "created": 1735689600,
                    "pricing": {"prompt": "0.000005", "completion": "0.000015"},
                    "context_length": 128000,
                    "architecture": {
                        "modality": "text+image->text",
                        "input_modalities": ["text", "image"],
                        "output_modalities": ["text"],
                        "tokenizer": "cl100k_base",
                    },
                    "top_provider": {
                        "is_moderated": True,
                        "context_length": 128000,
                        "max_completion_tokens": 16384,
                    },
                    "supported_parameters": ["temperature"],
                    "description": "General multimodal model",
                },
                "benchmark": {"data": []},
                "providers": {
                    "data": [
                        {
                            "name": "AWS Bedrock",
                            "icon": {
                                "url": "/images/icons/Bedrock.svg",
                                "className": "bedrock",
                            },
                        },
                        {
                            "name": "External CDN",
                            "icon": {
                                "url": "https://cdn.example.com/icons/gpt4o.svg",
                                "className": "external",
                            },
                        }
                    ]
                },
                "activity": {
                    "data": {
                        "top_apps": [
                            {
                                "rank": 1,
                                "app": {"title": "Demo App"},
                            }
                        ],
                        "top_apps_chart": [
                            {
                                "date": "2025-01-01",
                                "count": 42,
                            }
                        ],
                    }
                },
                "endpoints": {
                    "data": {
                        "id": "openai/gpt-4o",
                        "name": "GPT-4o",
                        "created": 1735689600,
                        "description": "General multimodal model",
                        "architecture": {
                            "modality": "text+image->text",
                            "input_modalities": ["text", "image"],
                            "output_modalities": ["text"],
                            "tokenizer": "cl100k_base",
                        },
                        "endpoints": [],
                    }
                },
            },
            {
                "_id": "llm-model-2",
                "id": "openai/gpt-4o-mini",
                "base": {
                    "id": "openai/gpt-4o-mini",
                    "canonical_slug": "openai/gpt-4o-mini",
                    "name": "GPT-4o Mini",
                    "created": 1735689600,
                    "pricing": {"prompt": "0.000001", "completion": "0.000003"},
                    "context_length": 128000,
                    "architecture": {
                        "modality": "text->text",
                        "input_modalities": ["text"],
                        "output_modalities": ["text"],
                        "tokenizer": "cl100k_base",
                    },
                    "top_provider": {
                        "is_moderated": True,
                        "context_length": 128000,
                        "max_completion_tokens": 16384,
                    },
                    "supported_parameters": ["temperature"],
                    "description": "Efficient text model",
                },
                "benchmark": {"data": []},
                "endpoints": {
                    "data": {
                        "id": "openai/gpt-4o-mini",
                        "name": "GPT-4o Mini",
                        "created": 1735689600,
                        "description": "Efficient text model",
                        "architecture": {
                            "modality": "text->text",
                            "input_modalities": ["text"],
                            "output_modalities": ["text"],
                            "tokenizer": "cl100k_base",
                        },
                        "endpoints": [],
                    }
                },
            },
        ],
        octo_head_docs=[
            {
                "_id": "octo-head-1",
                "brand_id": "brand-1",
                "created_by": "user-1",
                "created_at": "2025-01-01T00:00:00",
                "updated_at": "2025-01-01T00:00:00",
                "title": "Brand Octo Head",
                "capability_ids": ["capability-2", "capability-1"],
                "system_prompt": None,
            }
        ]
    )
    fake_db.capability.docs = [
        {
            "_id": "capability-1",
            "brand_id": "brand-1",
            "created_by": "user-1",
            "created_at": "2025-01-01T00:00:00",
            "updated_at": "2025-01-02T00:00:00",
            "title": "Image-to-Kids Story",
            "description": "Generate a story from an image.",
            "task_category_id": "task-1",
            "task_subcategory_id": "task-sub-1",
            "goal_category_id": "goal-1",
            "goal_subcategory_id": "goal-sub-1",
            "agent_orchestration_prompt": "One agent handles the full flow.",
            "preview_assets": [{"media_url": "https://example.com/a.png", "mime_type": "image/png", "order": 0}],
            "agent_ids": ["agent-1"],
            "agent_names": ["Story Agent"],
            "contributing_user_ids": ["user-a", "user-b"],
            "knowledge_contributor_names": ["Alice", "Bob"],
            "contributing_community_ids": ["community-a"],
            "collab_community_names": ["Parents United"],
        },
        {
            "_id": "capability-2",
            "brand_id": "brand-1",
            "created_by": "user-1",
            "created_at": "2025-01-03T00:00:00",
            "updated_at": "2025-01-04T00:00:00",
            "title": "Clip Planner",
            "description": "Plan short clips from long videos.",
            "task_category_id": "task-2",
            "task_subcategory_id": "task-sub-2",
            "goal_category_id": "",
            "goal_subcategory_id": "",
            "agent_orchestration_prompt": "Planner agent returns a clip sequence.",
            "preview_assets": [],
            "agent_ids": ["agent-2", "agent-3"],
            "agent_names": ["Planner Agent", "Editor Agent"],
            "contributing_user_ids": [],
            "contributing_community_ids": ["community-b", "community-c"],
            "collab_community_names": ["Shorts Club", "Video Guild"],
        },
    ]
    fake_db.agent.docs = [
        {
            "_id": "agent-1",
            "brand_id": "brand-1",
            "created_by": "user-1",
            "created_at": "2025-01-01T00:00:00",
            "updated_at": "2025-01-02T00:00:00",
            "name": "Story Agent",
            "description": "Turns images into story arcs.",
            "modality": "image+text->text",
            "system_prompt": "Write age-appropriate stories.",
            "llm_model": "openai/gpt-4o",
        },
        {
            "_id": "agent-2",
            "brand_id": "brand-1",
            "created_by": "user-1",
            "created_at": "2025-01-03T00:00:00",
            "updated_at": "2025-01-04T00:00:00",
            "name": "Planner Agent",
            "description": "Builds a short-form clip plan.",
            "modality": "video+text->text",
            "system_prompt": "Plan clip sequences.",
            "llm_model": "openai/gpt-4o-mini",
        },
        {
            "_id": "agent-3",
            "brand_id": "brand-1",
            "created_by": "user-1",
            "created_at": "2025-01-03T00:00:00",
            "updated_at": "2025-01-04T00:00:00",
            "name": "Editor Agent",
            "description": "Optimizes cuts and pacing.",
            "modality": "video+text->text",
            "system_prompt": "Refine cuts for retention.",
            "llm_model": "llm-model-2",
        },
    ]
    monkeypatch.setattr(capability_services, "db", fake_db)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get("/capabilities/octo-head/brand-1")

    assert response.status_code == 200
    payload = response.json()
    assert payload["octo_head"]["id"] == "octo-head-1"
    assert "brand_id" not in payload["octo_head"]
    assert "capability_ids" not in payload["octo_head"]
    assert [item["id"] for item in payload["capabilities"]] == ["capability-2", "capability-1"]
    assert payload["capabilities"][0]["is_added"] is True
    assert "task_category_id" not in payload["capabilities"][0]
    assert "task_subcategory_id" not in payload["capabilities"][0]
    assert "goal_category_id" not in payload["capabilities"][0]
    assert "goal_subcategory_id" not in payload["capabilities"][0]
    assert "agent_ids" not in payload["capabilities"][0]
    assert "contributing_user_ids" not in payload["capabilities"][0]
    assert "contributing_community_ids" not in payload["capabilities"][0]
    assert payload["capabilities"][0]["task_category"]["title"] == "Planning"
    assert payload["capabilities"][0]["task_subcategory"]["title"] == "Clip Selection"
    assert "category_id" not in payload["capabilities"][0]["task_subcategory"]
    assert payload["capabilities"][0]["goal_category"] is None
    assert payload["capabilities"][0]["goal_subcategory"] is None
    assert payload["capabilities"][0]["agents_detail"][0]["name"] == "Planner Agent"
    assert "brand_id" not in payload["capabilities"][0]["agents_detail"][0]
    assert payload["capabilities"][0]["agents_detail"][0]["created_at"] == "2025-01-03T00:00:00"
    assert payload["capabilities"][0]["agents_detail"][1]["llm_model"] == "llm-model-2"
    assert payload["capabilities"][0]["agents_detail"][0]["model_details"]["id"] == "openai/gpt-4o-mini"
    assert "_id" not in payload["capabilities"][0]["agents_detail"][1]["model_details"]
    assert payload["capabilities"][0]["contributing_communities"][0] == {
        "id": "community-b",
        "name": "Shorts Club",
    }
    assert payload["capabilities"][1]["preview_assets"][0]["mime_type"] == "image/png"
    assert payload["capabilities"][1]["task_category"]["type"] == "task"
    assert payload["capabilities"][1]["goal_category"]["title"] == "Growth"
    assert payload["capabilities"][1]["agents_detail"][0]["modality"] == "image+text->text"
    assert payload["capabilities"][1]["agents_detail"][0]["updated_at"] == "2025-01-02T00:00:00"
    assert payload["capabilities"][1]["agents_detail"][0]["model_details"]["base"]["name"] == "GPT-4o"
    assert payload["capabilities"][1]["agents_detail"][0]["model_details"]["providers"]["data"][0]["icon"]["url"] == "/models/proxy?url=https%3A%2F%2Fopenrouter.ai%2Fimages%2Ficons%2FBedrock.svg"
    assert payload["capabilities"][1]["agents_detail"][0]["model_details"]["providers"]["data"][1]["icon"]["url"] == "/models/proxy?url=https%3A%2F%2Fcdn.example.com%2Ficons%2Fgpt4o.svg"
    assert "endpoints" not in payload["capabilities"][1]["agents_detail"][0]["model_details"]
    assert "top_apps" not in payload["capabilities"][1]["agents_detail"][0]["model_details"]["activity"]["data"]
    assert payload["capabilities"][1]["agents_detail"][0]["model_details"]["activity"]["data"]["top_apps_chart"][0]["count"] == 42
    assert payload["capabilities"][1]["contributing_users"] == [
        {"id": "user-a", "name": "Alice"},
        {"id": "user-b", "name": "Bob"},
    ]


@pytest.mark.asyncio
async def test_models_proxy_fetches_openrouter_asset(monkeypatch):
    class FakeProxyClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def get(self, url: str):
            assert url == "https://openrouter.ai/images/icons/Bedrock.svg"
            return FakeBinaryResponse(
                content=b"<svg />",
                headers={
                    "content-type": "image/svg+xml",
                    "cache-control": "public, max-age=86400",
                    "etag": "bedrock-etag",
                },
            )

    original_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        repositories_services.httpx,
        "AsyncClient",
        lambda *args, **kwargs: (
            original_async_client(*args, **kwargs)
            if kwargs.get("transport") is not None
            else FakeProxyClient()
        ),
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get(
            "/models/proxy",
            params={"url": "https://openrouter.ai/images/icons/Bedrock.svg"},
        )

    assert response.status_code == 200
    assert response.text == "<svg />"
    assert response.headers["content-type"].startswith("image/svg+xml")
    assert response.headers["cache-control"] == "public, max-age=86400"
    assert response.headers["etag"] == "bedrock-etag"


@pytest.mark.asyncio
async def test_models_proxy_fetches_non_openrouter_asset(monkeypatch):
    class FakeProxyClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def get(self, url: str):
            assert url == "https://example.com/icon.svg"
            return FakeBinaryResponse(
                content=b"png-binary",
                headers={
                    "content-type": "image/png",
                    "cache-control": "public, max-age=1200",
                },
            )

    original_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        repositories_services.httpx,
        "AsyncClient",
        lambda *args, **kwargs: (
            original_async_client(*args, **kwargs)
            if kwargs.get("transport") is not None
            else FakeProxyClient()
        ),
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get(
            "/models/proxy",
            params={"url": "https://example.com/icon.svg"},
        )

    assert response.status_code == 200
    assert response.text == "png-binary"
    assert response.headers["content-type"].startswith("image/png")
    assert response.headers["cache-control"] == "public, max-age=1200"


@pytest.mark.asyncio
async def test_models_proxy_rejects_non_http_urls():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        response = await client.get(
            "/models/proxy",
            params={"url": "ftp://example.com/icon.svg"},
        )

    assert response.status_code == 400
    assert response.json()["detail"] == "Only absolute http/https URLs are allowed"
