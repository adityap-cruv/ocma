# Capability API Frontend Integration Guide

This guide explains how to integrate the capability APIs from the frontend.

## Base URL

Use your backend host, for example:

`http://localhost:8000`

All endpoints below are under:

`/capabilities`

## Recommended Page-Load Sequence

When the capability listing page opens:

1. Call `GET /capabilities/categories`
2. Call `GET /capabilities/filter` (initial list, default sorting)

This ensures filter chips/dropdowns are ready before rendering list controls.

## 1) Get Categories

### Endpoint

`GET /capabilities/categories`

### Purpose

Get category options for filter UI (with counts).

### Response Shape

```json
{
  "status": "success",
  "categories": [
    { "key": "goal", "title": "Goal", "count": 12 },
    { "key": "task", "title": "Task", "count": 19 }
  ]
}
```

### Frontend Usage

- Build category filter UI from `categories`.
- Use `key` as the API value when calling filter endpoint.

## 2) List / Filter / Sort Capabilities

### Endpoint

`GET /capabilities/filter`

### Supported Query Params

- `owner`: exact owner match
- `category`: `goal` or `task`
- `title_contains`: case-insensitive title search
- `min_agents`, `max_agents`
- `min_collab_communities`, `max_collab_communities`
- `min_knowledge_contributors`, `max_knowledge_contributors`
- `sort_by`: `title | owner | agents | collab_communities | knowledge_contributors | created_at | updated_at`
- `sort_order`: `asc | desc`

### Example

`GET /capabilities/filter?category=goal&min_agents=2&sort_by=knowledge_contributors&sort_order=desc`

### Response Shape

```json
{
  "status": "success",
  "count": 2,
  "capabilities": [
    {
      "title": "Campaign Planner",
      "owner": "marketing-team",
      "agents": 4,
      "collab_communities": 2,
      "knowledge_contributors": 9,
      "categories": ["goal", "task"]
    }
  ]
}
```

### Frontend Usage

- Use this same endpoint for:
  - initial list
  - search
  - filters
  - sorting
- Re-fetch on filter/sort changes.

## 3) Generate Capabilities (Optional authoring flow)

### Endpoint

`POST /capabilities/generate`

### Request

```json
{
  "prompt": "Plan a marketing workflow for product launch",
  "model": "openai/gpt-oss-120b"
}
```

### Response

Returns generated `capabilities` and persists them to MongoDB collection `ai-capability`.

## Category Notes

- Category values are enum-based: `goal`, `task`.
- Seed/test scripts should only insert these values.

## Error Handling

- `500`: backend/db/provider issue.
- `502`: LLM/provider response issue for generation.

Recommended UI behavior:

- Show inline retry action for list/filter calls.
- Keep prior successful list rendered while retrying filters.

## Minimal Frontend Pseudocode

```ts
async function loadCapabilityPage() {
  const categoriesRes = await api.get("/capabilities/categories");
  setCategories(categoriesRes.categories);

  const listRes = await api.get("/capabilities/filter", {
    params: { sort_by: "created_at", sort_order: "desc" }
  });
  setCapabilities(listRes.capabilities);
}
```

