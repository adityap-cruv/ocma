# Capability API Integration Guide V2

This guide describes the current capability API contract in this codebase.

It reflects the normalized taxonomy model used in storage:

- `task_category_id`
- `task_subcategory_id`
- `goal_category_id`
- `goal_subcategory_id`

The capability list and octo-head APIs now return those exact fields directly.
Do not expect a derived `categories: ["task", "goal"]` array in capability responses.

## Base URL

Use same-origin relative paths when possible:

```ts
const API_BASE = "";
```

Examples in this guide are shown as relative paths.

## Taxonomy Model

Each capability stores four normalized taxonomy references:

```ts
type CapabilityTaxonomy = {
  task_category_id: string;
  task_subcategory_id: string;
  goal_category_id: string;
  goal_subcategory_id: string;
};
```

Rules:

- Empty string means that side of the taxonomy is not set.
- Use `/categories` to fetch display labels and picker options.
- Persist and filter using IDs, not human-readable titles.

## Endpoint Summary

```text
GET  /categories
GET  /capabilities/filter
POST /capabilities/generate-draft
POST /capabilities/save-approved
POST /capabilities/octo-head/add
POST /capabilities/octo-head/remove
GET  /capabilities/octo-head/{brand_id}
```

## 1. List Categories

Fetch task/goal categories with nested subcategories.

### Request

```http
GET /categories
```

Optional filter:

```http
GET /categories?type=task
```

### Response

```json
{
  "status": "success",
  "count": 2,
  "categories": [
    {
      "id": "category-task-1",
      "type": "task",
      "title": "repurpose",
      "subcategories": [
        {
          "id": "subcategory-task-1",
          "category_id": "category-task-1",
          "title": "clip planning"
        }
      ]
    },
    {
      "id": "category-goal-1",
      "type": "goal",
      "title": "audience growth",
      "subcategories": [
        {
          "id": "subcategory-goal-1",
          "category_id": "category-goal-1",
          "title": "short reach"
        }
      ]
    }
  ]
}
```

### TypeScript Types

```ts
export type SubcategoryListItem = {
  id: string;
  category_id: string;
  title: string;
};

export type CategoryListItem = {
  id: string;
  type: "task" | "goal";
  title: string;
  subcategories: SubcategoryListItem[];
};

export type CategoryListResponse = {
  status: "success";
  count: number;
  categories: CategoryListItem[];
};
```

## 2. List / Filter Capabilities

Use this endpoint for capability galleries, search, and filterable browse views.

### Request

```http
GET /capabilities/filter
```

Supported query params:

- `owner`: exact brand id match
- `octo_head_brand_id`: marks returned capabilities with `is_added`
- `category`: broad filter, `task` or `goal`
- `task_category_id`: exact task category id
- `task_subcategory_id`: exact task subcategory id
- `goal_category_id`: exact goal category id
- `goal_subcategory_id`: exact goal subcategory id
- `title_contains`: case-insensitive title search
- `min_agents`, `max_agents`
- `min_collab_communities`, `max_collab_communities`
- `min_knowledge_contributors`, `max_knowledge_contributors`
- `sort_by`: `title | owner | agents | collab_communities | knowledge_contributors | likes | protected_last_months | domains | followings | created_at | updated_at`
- `sort_order`: `asc | desc`

### Example Requests

```http
GET /capabilities/filter?owner=brand-1&octo_head_brand_id=brand-1
```

```http
GET /capabilities/filter?task_category_id=category-task-1&task_subcategory_id=subcategory-task-1
```

```http
GET /capabilities/filter?goal_category_id=category-goal-1&sort_by=agents&sort_order=desc
```

### Response

```json
{
  "status": "success",
  "count": 1,
  "capabilities": [
    {
      "id": "capability-1",
      "title": "Video Repurposing Planner",
      "description": "Plans how creators can turn long videos into short clips.",
      "owner": "brand-1",
      "is_published": false,
      "is_cloned": false,
      "likes": 0,
      "protected_last_months": 0,
      "protected_last_months_trend": [],
      "domains": 0,
      "followings": 0,
      "agent_names": ["Intake Strategist", "Publishing Planner"],
      "collab_community_names": [],
      "knowledge_contributor_names": [],
      "task_category_id": "category-task-1",
      "task_subcategory_id": "subcategory-task-1",
      "goal_category_id": "category-goal-1",
      "goal_subcategory_id": "subcategory-goal-1",
      "agents": 2,
      "collab_communities": 0,
      "knowledge_contributors": 0,
      "is_added": true
    }
  ]
}
```

### TypeScript Types

```ts
export type CapabilityListItem = {
  id: string;
  title: string;
  description: string;
  owner: string;
  is_published: boolean;
  is_cloned: boolean;
  likes: number;
  protected_last_months: number;
  protected_last_months_trend: number[];
  domains: number;
  followings: number;
  agent_names: string[];
  collab_community_names: string[];
  knowledge_contributor_names: string[];
  task_category_id: string;
  task_subcategory_id: string;
  goal_category_id: string;
  goal_subcategory_id: string;
  agents: number;
  collab_communities: number;
  knowledge_contributors: number;
  is_added: boolean;
};

export type CapabilityListResponse = {
  status: "success";
  count: number;
  capabilities: CapabilityListItem[];
};
```

### Frontend Notes

- Use taxonomy IDs directly for filtering and local state.
- To render simple chips like `Task` or `Goal`, infer them from whether the corresponding category IDs are non-empty.
- `is_added` is computed against `octo_head_brand_id`. If omitted, it will be `false`.

## 3. Generate Draft

This endpoint streams capability planning over SSE and returns a structured draft when the planner decides to create one.

### Request

```json
{
  "prompt": "Help creators turn long videos into short clips",
  "model": "openai/gpt-oss-120b"
}
```

### Request Type

```ts
export type CapabilityDraftGenerationRequest = {
  prompt: string;
  model?: string;
};
```

### Draft Shape

This is the payload you should expect when the stream emits a draft and the payload you send back to `save-approved`.

```ts
export type CapabilityAgentDraft = {
  name: string;
  description: string;
  modality: string;
  system_prompt: string;
  llm_model: string;
};

export type CapabilityDraft = {
  title: string;
  description: string;
  task: string;
  sub_task: string;
  goal: string;
  sub_goal: string;
  agent_orchestration_prompt: string;
  agents: CapabilityAgentDraft[];
};
```

### Frontend Notes

- Treat `render_capability` or the terminal `final` event carrying `draft` as the authoritative structured draft.
- Do not fabricate taxonomy IDs on the client at draft time. The backend creates or reuses taxonomy records during `save-approved`.

## 4. Save Approved Capability

Persist a reviewed draft and normalize taxonomy into stored category/subcategory IDs.

### Request

```json
{
  "brand_id": "brand-1",
  "created_by": "user-1",
  "capability": {
    "title": "Video Repurposing Planner",
    "description": "Plans how creators can turn long videos into short clips.",
    "task": "repurpose",
    "sub_task": "clip planning",
    "goal": "audience growth",
    "sub_goal": "short reach",
    "agent_orchestration_prompt": "The intake strategist receives the request first and hands a structured brief to downstream agents.",
    "agents": [
      {
        "name": "Intake Strategist",
        "description": "Clarifies user goals and builds the execution brief.",
        "modality": "text->text",
        "system_prompt": "Clarify the request and produce a concise clip strategy brief.",
        "llm_model": "openai/gpt-4o"
      }
    ]
  }
}
```

### Response

```json
{
  "status": "success",
  "capability_id": "capability-1",
  "task_category": {
    "id": "category-task-1",
    "title": "repurpose",
    "type": "task",
    "reused": false
  },
  "task_subcategory": {
    "id": "subcategory-task-1",
    "title": "clip planning",
    "category_id": "category-task-1",
    "reused": false
  },
  "goal_category": {
    "id": "category-goal-1",
    "title": "audience growth",
    "type": "goal",
    "reused": false
  },
  "goal_subcategory": {
    "id": "subcategory-goal-1",
    "title": "short reach",
    "category_id": "category-goal-1",
    "reused": false
  },
  "agents": [
    {
      "id": "agent-1",
      "name": "Intake Strategist"
    }
  ],
  "octo_head": {
    "id": "octo-head-1",
    "brand_id": "brand-1",
    "title": "repurpose",
    "capability_ids": ["capability-1"],
    "reused": false
  }
}
```

### TypeScript Types

```ts
export type SavedCategoryReference = {
  id: string;
  title: string;
  type: "task" | "goal";
  reused: boolean;
};

export type SavedSubcategoryReference = {
  id: string;
  title: string;
  category_id: string;
  reused: boolean;
};

export type SavedAgentReference = {
  id: string;
  name: string;
};

export type SavedOctoHeadReference = {
  id: string;
  brand_id: string;
  title: string;
  capability_ids: string[];
  reused: boolean;
};

export type CapabilitySaveApprovedResponse = {
  status: "success";
  capability_id: string;
  task_category: SavedCategoryReference;
  task_subcategory: SavedSubcategoryReference;
  goal_category: SavedCategoryReference;
  goal_subcategory: SavedSubcategoryReference;
  agents: SavedAgentReference[];
  octo_head: SavedOctoHeadReference;
};
```

### Frontend Notes

- `capability_id` is the canonical stored capability ID.
- The saved capability itself now stores the four taxonomy ID fields, not task/goal title strings.
- Use the returned taxonomy references to hydrate local lookup maps immediately after save.

## 5. Add Capability To Octo Head

### Request

```json
{
  "brand_id": "brand-1",
  "capability_id": "capability-1",
  "created_by": "user-1"
}
```

### Response

```json
{
  "status": "success",
  "action": "added",
  "capability_id": "capability-1",
  "octo_head": {
    "id": "octo-head-1",
    "brand_id": "brand-1",
    "title": "Brand Octo Head",
    "capability_ids": ["capability-1"],
    "reused": true
  }
}
```

## 6. Remove Capability From Octo Head

### Request

```json
{
  "brand_id": "brand-1",
  "capability_id": "capability-1"
}
```

### Response

```json
{
  "status": "success",
  "action": "removed",
  "capability_id": "capability-1",
  "octo_head": {
    "id": "octo-head-1",
    "brand_id": "brand-1",
    "title": "Brand Octo Head",
    "capability_ids": [],
    "reused": true
  }
}
```

## 7. Get Octo Head For Brand

Fetch the octo head summary and hydrated capability records for a brand.

### Request

```http
GET /capabilities/octo-head/brand-1
```

### Response

```json
{
  "status": "success",
  "octo_head": {
    "id": "octo-head-1",
    "title": "Brand Octo Head",
    "reused": true
  },
  "capabilities": [
    {
      "id": "capability-2",
      "title": "Clip Planner",
      "description": "Plan short clips from long videos.",
      "owner": "brand-1",
      "task_category": {
        "id": "category-task-2",
        "title": "Planning",
        "type": "task"
      },
      "task_subcategory": {
        "id": "subcategory-task-2",
        "title": "Clip Selection"
      },
      "goal_category": null,
      "goal_subcategory": null,
      "agent_orchestration_prompt": "Planner agent returns a clip sequence.",
      "preview_assets": [],
      "agents_detail": [
        {
          "id": "agent-2",
          "created_by": "user-1",
          "created_at": "2025-01-03T00:00:00",
          "updated_at": "2025-01-04T00:00:00",
          "name": "Planner Agent",
          "description": "Builds a short-form clip plan.",
          "modality": "video+text->text",
          "system_prompt": "Plan clip sequences.",
          "llm_model": "openai/gpt-4o-mini",
          "model_details": {
            "id": "openai/gpt-4o-mini",
            "base": {
              "name": "GPT-4o Mini",
              "context_length": 128000
            }
          }
        },
        {
          "id": "agent-3",
          "created_by": "user-1",
          "created_at": "2025-01-03T00:00:00",
          "updated_at": "2025-01-04T00:00:00",
          "name": "Editor Agent",
          "description": "Optimizes cuts and pacing.",
          "modality": "video+text->text",
          "system_prompt": "Refine cuts for retention.",
          "llm_model": "openai/gpt-4o-mini",
          "model_details": {
            "id": "openai/gpt-4o-mini",
            "base": {
              "name": "GPT-4o Mini",
              "context_length": 128000
            }
          }
        }
      ],
      "contributing_users": [],
      "contributing_communities": [
        {
          "id": "community-b",
          "name": "Shorts Club"
        },
        {
          "id": "community-c",
          "name": "Video Guild"
        }
      ],
      "agents": 2,
      "collab_communities": 2,
      "knowledge_contributors": 0,
      "is_added": true
    }
  ]
}
```

### TypeScript Type

```ts
export type PreviewAsset = {
  media_url: string;
  mime_type: string;
  order: number;
};

export type CapabilityCategoryReference = {
  id: string;
  title: string;
  type: "task" | "goal";
};

export type CapabilitySubcategoryReference = {
  id: string;
  title: string;
};

export type CapabilityNamedReference = {
  id: string;
  name: string;
};

export type CapabilityAgentReference = {
  id: string;
  created_by: string;
  created_at: string;
  updated_at: string;
  name: string;
  description: string;
  modality: string | null;
  system_prompt: string;
  llm_model: string | null;
  model_details: Record<string, unknown> | null;
};

export type OctoCapabilityResponse = {
  id: string;
  title: string;
  description: string;
  owner: string;
  task_category: CapabilityCategoryReference | null;
  task_subcategory: CapabilitySubcategoryReference | null;
  goal_category: CapabilityCategoryReference | null;
  goal_subcategory: CapabilitySubcategoryReference | null;
  agent_orchestration_prompt: string;
  preview_assets: PreviewAsset[];
  agents_detail: CapabilityAgentReference[];
  contributing_users: CapabilityNamedReference[];
  contributing_communities: CapabilityNamedReference[];
  agents: number;
  collab_communities: number;
  knowledge_contributors: number;
  is_added: boolean;
};

export type OctoHeadDetailReference = {
  id: string;
  title: string;
  reused: boolean;
};

export type OctoHeadByBrandResponse = {
  status: "success";
  octo_head: OctoHeadDetailReference;
  capabilities: OctoCapabilityResponse[];
};
```

## Migration Notes

If your frontend was built against the older capability response shape:

Old assumption:

```ts
categories: Array<"task" | "goal">;
```

New contract:

```ts
task_category_id: string;
task_subcategory_id: string;
goal_category_id: string;
goal_subcategory_id: string;
```

Migration steps:

1. Remove reads of `capability.categories`.
2. Store taxonomy selections as IDs from `/categories`.
3. Use ID presence to render broad `Task` / `Goal` UI badges when needed.
4. Use exact ID filters when querying `/capabilities/filter`.

## Minimal Client Helpers

```ts
export async function getCategories(type?: "task" | "goal") {
  const search = new URLSearchParams();
  if (type) search.set("type", type);
  const suffix = search.toString() ? `?${search.toString()}` : "";
  const response = await fetch(`/categories${suffix}`);
  if (!response.ok) throw new Error(`Failed to fetch categories: ${response.status}`);
  return (await response.json()) as CategoryListResponse;
}

export async function getCapabilities(params: {
  owner?: string;
  octoHeadBrandId?: string;
  taskCategoryId?: string;
  taskSubcategoryId?: string;
  goalCategoryId?: string;
  goalSubcategoryId?: string;
  titleContains?: string;
}) {
  const search = new URLSearchParams();
  if (params.owner) search.set("owner", params.owner);
  if (params.octoHeadBrandId) search.set("octo_head_brand_id", params.octoHeadBrandId);
  if (params.taskCategoryId) search.set("task_category_id", params.taskCategoryId);
  if (params.taskSubcategoryId) search.set("task_subcategory_id", params.taskSubcategoryId);
  if (params.goalCategoryId) search.set("goal_category_id", params.goalCategoryId);
  if (params.goalSubcategoryId) search.set("goal_subcategory_id", params.goalSubcategoryId);
  if (params.titleContains) search.set("title_contains", params.titleContains);
  const response = await fetch(`/capabilities/filter?${search.toString()}`);
  if (!response.ok) throw new Error(`Failed to fetch capabilities: ${response.status}`);
  return (await response.json()) as CapabilityListResponse;
}

export async function saveApprovedCapability(payload: {
  brand_id: string;
  created_by: string;
  capability: CapabilityDraft;
}) {
  const response = await fetch("/capabilities/save-approved", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  });
  if (!response.ok) throw new Error(`Failed to save capability: ${response.status}`);
  return (await response.json()) as CapabilitySaveApprovedResponse;
}
```
