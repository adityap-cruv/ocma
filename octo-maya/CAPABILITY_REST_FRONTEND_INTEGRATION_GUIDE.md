# Capability REST API Integration Guide

This document covers the non-streaming HTTP endpoints relevant to capabilities and OctoHead integration.

Excluded on purpose:

- `POST /capabilities/generate-draft`

Those are streaming flows and should be handled separately.

## Mounted REST Endpoints

### Health

#### `GET /`

Health check.

Response:

```json
{
  "status": "healthy",
  "service": "AI Models API",
  "version": "1.0.0",
  "environment": "local"
}
```

### Capabilities

#### `GET /capabilities/filter`

List/filter capability summaries.

Query params:

- `owner?: string`
- `octo_head_brand_id?: string`
- `category?: "task" | "goal"`
- `title_contains?: string`
- `min_agents?: number`
- `max_agents?: number`
- `min_collab_communities?: number`
- `max_collab_communities?: number`
- `min_knowledge_contributors?: number`
- `max_knowledge_contributors?: number`
- `sort_by?: "title" | "owner" | "agents" | "collab_communities" | "knowledge_contributors" | "created_at" | "updated_at"`
- `sort_order?: "asc" | "desc"`

Example:

```http
GET /capabilities/filter?owner=brand-1&category=goal&octo_head_brand_id=brand-1&sort_by=agents&sort_order=desc
```

Success response:

```json
{
  "status": "success",
  "count": 1,
  "capabilities": [
    {
      "id": "capability-1",
      "title": "Image-to-Kids Story",
      "description": "Generate a story from an image.",
      "owner": "brand-1",
      "task_category_id": "task-1",
      "task_subcategory_id": "task-sub-1",
      "goal_category_id": "goal-1",
      "goal_subcategory_id": "goal-sub-1",
      "agents": 1,
      "collab_communities": 1,
      "knowledge_contributors": 2,
      "is_added": true
    }
  ]
}
```

Frontend notes:

- `is_added` is computed against `octo_head_brand_id`
- if `octo_head_brand_id` is omitted, `is_added` will be `false`
- use this endpoint to power:
  - capability gallery
  - capability search
  - “already added” state on add buttons

#### `POST /capabilities/save-approved`

Persist a reviewed capability draft.

Request:

```json
{
  "brand_id": "brand-1",
  "created_by": "user-1",
  "capability": {
    "title": "Image-to-Kids Story",
    "description": "Generate a brief, kid-friendly story from a single image.",
    "task": "image story",
    "sub_task": "short story",
    "goal": "kids story",
    "sub_goal": "simple narrative",
    "agent_orchestration_prompt": "User provides an image. The StoryCreator agent processes the image and returns a short children's story.",
    "agents": [
      {
        "name": "StoryCreator",
        "description": "Creates a short children's story from an image.",
        "modality": "image->text",
        "system_prompt": "Create a short, age-appropriate story from the image.",
        "llm_model": "openai/gpt-4o"
      }
    ]
  }
}
```

Success response:

```json
{
  "status": "success",
  "capability_id": "capability-123",
  "task_category": {
    "id": "category-1",
    "title": "image story",
    "type": "task",
    "reused": false
  },
  "task_subcategory": {
    "id": "subcategory-1",
    "title": "short story",
    "category_id": "category-1",
    "reused": false
  },
  "goal_category": {
    "id": "category-2",
    "title": "kids story",
    "type": "goal",
    "reused": false
  },
  "goal_subcategory": {
    "id": "subcategory-2",
    "title": "simple narrative",
    "category_id": "category-2",
    "reused": false
  },
  "agents": [
    {
      "id": "agent-1",
      "name": "StoryCreator"
    }
  ],
  "octo_head": {
    "id": "octo-head-1",
    "brand_id": "brand-1",
    "title": "Image-to-Kids Story",
    "capability_ids": ["capability-123"],
    "reused": false
  }
}
```

Frontend notes:

- this endpoint also creates or updates the brand’s OctoHead
- use the returned `capability_id` as the canonical new capability ID
- use `octo_head.capability_ids` to refresh local added state

#### `POST /capabilities/octo-head/add`

Add a capability to the OctoHead for a brand.

Request:

```json
{
  "brand_id": "brand-1",
  "capability_id": "capability-123",
  "created_by": "user-1"
}
```

Success response:

```json
{
  "status": "success",
  "action": "added",
  "capability_id": "capability-123",
  "octo_head": {
    "id": "octo-head-1",
    "brand_id": "brand-1",
    "title": "Brand Octo Head",
    "capability_ids": ["capability-123"],
    "reused": true
  }
}
```

Frontend notes:

- use this for an “Add to OctoHead” CTA from a capability list/detail view
- after success:
  - set `is_added = true` for that capability
  - refresh the OctoHead view if it is visible

#### `POST /capabilities/octo-head/remove`

Remove a capability from the brand’s OctoHead.

Request:

```json
{
  "brand_id": "brand-1",
  "capability_id": "capability-123"
}
```

Success response:

```json
{
  "status": "success",
  "action": "removed",
  "capability_id": "capability-123",
  "octo_head": {
    "id": "octo-head-1",
    "brand_id": "brand-1",
    "title": "Brand Octo Head",
    "capability_ids": [],
    "reused": true
  }
}
```

Frontend notes:

- use this for a “Remove from OctoHead” CTA
- after success:
  - set `is_added = false` for that capability
  - remove it from the in-memory OctoHead capability list

#### `GET /capabilities/octo-head/{brand_id}`

Fetch the OctoHead for a brand and hydrate all linked capabilities.

Example:

```http
GET /capabilities/octo-head/brand-1
```

Success response:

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
        "id": "task-2",
        "title": "Planning",
        "type": "task"
      },
      "task_subcategory": {
        "id": "task-sub-2",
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

Frontend notes:

- use this for the OctoHead detail page or side panel
- `capabilities` is already hydrated and display-ready
- each capability now includes hydrated taxonomy objects plus best-effort child objects for agents, contributors, and communities
- each hydrated agent also includes `model_details` when its `llm_model` matches a document in `ai-model-filtered` by `id` or `_id`
- every returned capability has `is_added: true`

### Octo Head

These older routes are still mounted, but frontend should usually prefer the `/capabilities/octo-head/*` routes for capability-management workflows.

#### `POST /octo-head`

Create an OctoHead directly.

Request:

```json
{
  "brand_id": "brand-1",
  "created_by": "user-1",
  "title": "Brand Octo Head",
  "capability_ids": ["67fe3d0f7c7f7c1234567890"],
  "system_prompt": null
}
```

Success response:

```json
{
  "status": "success",
  "octo_head": {
    "id": "octo-head-1",
    "brand_id": "brand-1",
    "created_by": "user-1",
    "created_at": "2026-03-13T00:00:00Z",
    "updated_at": "2026-03-13T00:00:00Z",
    "title": "Brand Octo Head",
    "capability_ids": ["67fe3d0f7c7f7c1234567890"],
    "system_prompt": null
  }
}
```

#### `GET /octo-head`

List all OctoHeads.

Success response:

```json
{
  "status": "success",
  "count": 1,
  "octo_heads": [
    {
      "id": "octo-head-1",
      "brand_id": "brand-1",
      "created_by": "user-1",
      "created_at": "2026-03-13T00:00:00Z",
      "updated_at": "2026-03-13T00:00:00Z",
      "title": "Brand Octo Head",
      "capability_ids": ["capability-123"],
      "system_prompt": null
    }
  ]
}
```

## TypeScript Types

```ts
export type CapabilityListItem = {
  id: string;
  title: string;
  description: string;
  owner: string;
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

export type SavedOctoHeadReference = {
  id: string;
  brand_id: string;
  title: string;
  capability_ids: string[];
  reused: boolean;
};

export type CapabilityOctoHeadMutationResponse = {
  status: "success";
  action: "added" | "removed";
  capability_id: string;
  octo_head: SavedOctoHeadReference;
};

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

## Suggested Frontend Usage

### Capability List Page

Use:

- `GET /capabilities/filter`

Pass:

- `octo_head_brand_id` if you want add/remove button state in the list

Button logic:

- `is_added === true` -> show `Remove`
- `is_added === false` -> show `Add`

### Capability Draft Save

Use:

- `POST /capabilities/save-approved`

After success:

- navigate to saved capability page
- or refresh the capability list
- or refresh the OctoHead panel

### OctoHead Panel / Page

Use:

- `GET /capabilities/octo-head/{brand_id}`

For actions:

- add -> `POST /capabilities/octo-head/add`
- remove -> `POST /capabilities/octo-head/remove`

## Fetch Helpers

```ts
export async function fetchCapabilities(params: Record<string, string>) {
  const search = new URLSearchParams(params);
  const response = await fetch(`/capabilities/filter?${search.toString()}`);
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

export async function saveApprovedCapability(body: any) {
  const response = await fetch("/capabilities/save-approved", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

export async function addCapabilityToOctoHead(body: {
  brand_id: string;
  capability_id: string;
  created_by?: string;
}) {
  const response = await fetch("/capabilities/octo-head/add", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

export async function removeCapabilityFromOctoHead(body: {
  brand_id: string;
  capability_id: string;
}) {
  const response = await fetch("/capabilities/octo-head/remove", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

export async function fetchOctoHeadByBrand(brandId: string) {
  const response = await fetch(`/capabilities/octo-head/${brandId}`);
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}
```

## Error Handling

Common statuses:

- `200` success
- `400` invalid payload or invalid relation
- `404` capability or octo head not found
- `422` validation error
- `500` backend/database failure

Frontend rule:

- preserve current UI state on mutation failure
- show inline error near the relevant CTA
- optimistic updates are fine, but revert on failure
