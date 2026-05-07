# Capability List and Categories API Integration Guide

This guide covers the two REST APIs frontend should use for:

- listing capabilities
- listing capability categories

Base URL examples:

- local: `http://localhost:8000`
- same-origin frontend: use relative paths like `/capabilities/filter`

## Endpoints

### 1. List capabilities

`GET /capabilities/filter`

This is the current capability list endpoint. It supports both plain listing and filtered listing.

### 2. List categories

`GET /categories`

This returns the available capability categories from the `capability_category` collection,
and each category now includes its nested subcategories.

You can optionally filter by category type.

## 1. Capability List API

### Request

`GET /capabilities/filter`

Supported query params:

- `owner`: exact brand id match
- `octo_head_brand_id`: marks each capability with `is_added=true/false` for that brand's octo head
- `category`: `task` or `goal`
- `task_category_id`: exact task category id match
- `task_subcategory_id`: exact task subcategory id match
- `goal_category_id`: exact goal category id match
- `goal_subcategory_id`: exact goal subcategory id match
- `title_contains`: case-insensitive title search
- `min_agents`
- `max_agents`
- `min_collab_communities`
- `max_collab_communities`
- `min_knowledge_contributors`
- `max_knowledge_contributors`
- `sort_by`: `title`, `owner`, `agents`, `collab_communities`, `knowledge_contributors`, `created_at`, `updated_at`
- `sort_order`: `asc` or `desc`

### Response shape

```ts
type CapabilityCategoryType = "task" | "goal";

type CapabilityListItem = {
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

type CapabilityListResponse = {
  status: "success";
  count: number;
  capabilities: CapabilityListItem[];
};
```

### Example request

```http
GET /capabilities/filter?title_contains=story&category=task&octo_head_brand_id=brand-1&sort_by=created_at&sort_order=desc
```

```http
GET /capabilities/filter?task_category_id=task-1&goal_category_id=goal-1&octo_head_brand_id=brand-1
```

```http
GET /capabilities/filter?task_category_id=task-1&task_subcategory_id=task-sub-2&goal_category_id=goal-1&goal_subcategory_id=goal-sub-2
```

### Example response

```json
{
  "status": "success",
  "count": 2,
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
      "collab_communities": 0,
      "knowledge_contributors": 0,
      "is_added": true
    },
    {
      "id": "capability-2",
      "title": "Story Clip Planner",
      "description": "Plan short clips from long-form story videos.",
      "owner": "brand-1",
      "task_category_id": "task-2",
      "task_subcategory_id": "task-sub-2",
      "goal_category_id": "",
      "goal_subcategory_id": "",
      "agents": 2,
      "collab_communities": 1,
      "knowledge_contributors": 3,
      "is_added": false
    }
  ]
}
```

### Frontend fetch helper

```ts
export type GetCapabilitiesParams = {
  owner?: string;
  octoHeadBrandId?: string;
  category?: "task" | "goal";
  taskCategoryId?: string;
  goalCategoryId?: string;
  taskSubcategoryId?: string;
  goalSubcategoryId?: string;
  titleContains?: string;
  minAgents?: number;
  maxAgents?: number;
  minCollabCommunities?: number;
  maxCollabCommunities?: number;
  minKnowledgeContributors?: number;
  maxKnowledgeContributors?: number;
  sortBy?:
    | "title"
    | "owner"
    | "agents"
    | "collab_communities"
    | "knowledge_contributors"
    | "created_at"
    | "updated_at";
  sortOrder?: "asc" | "desc";
};

export async function getCapabilities(
  params: GetCapabilitiesParams = {},
  baseUrl = ""
): Promise<CapabilityListResponse> {
  const search = new URLSearchParams();

  if (params.owner) search.set("owner", params.owner);
  if (params.octoHeadBrandId) {
    search.set("octo_head_brand_id", params.octoHeadBrandId);
  }
  if (params.category) search.set("category", params.category);
  if (params.taskCategoryId) {
    search.set("task_category_id", params.taskCategoryId);
  }
  if (params.taskSubcategoryId) {
    search.set("task_subcategory_id", params.taskSubcategoryId);
  }
  if (params.goalCategoryId) {
    search.set("goal_category_id", params.goalCategoryId);
  }
  if (params.goalSubcategoryId) {
    search.set("goal_subcategory_id", params.goalSubcategoryId);
  }
  if (params.titleContains) search.set("title_contains", params.titleContains);
  if (params.minAgents != null) search.set("min_agents", String(params.minAgents));
  if (params.maxAgents != null) search.set("max_agents", String(params.maxAgents));
  if (params.minCollabCommunities != null) {
    search.set("min_collab_communities", String(params.minCollabCommunities));
  }
  if (params.maxCollabCommunities != null) {
    search.set("max_collab_communities", String(params.maxCollabCommunities));
  }
  if (params.minKnowledgeContributors != null) {
    search.set(
      "min_knowledge_contributors",
      String(params.minKnowledgeContributors)
    );
  }
  if (params.maxKnowledgeContributors != null) {
    search.set(
      "max_knowledge_contributors",
      String(params.maxKnowledgeContributors)
    );
  }
  if (params.sortBy) search.set("sort_by", params.sortBy);
  if (params.sortOrder) search.set("sort_order", params.sortOrder);

  const response = await fetch(
    `${baseUrl}/capabilities/filter?${search.toString()}`,
    {
      method: "GET",
      headers: { "Content-Type": "application/json" }
    }
  );

  if (!response.ok) {
    throw new Error(`Failed to fetch capabilities: ${response.status}`);
  }

  return response.json();
}
```

### Recommended UI usage

- Use `octo_head_brand_id` whenever the list is shown in an "Add to Octo Head" screen.
- Drive add/remove button state from `is_added`.
- Infer lightweight `Task`/`Goal` chips from whether the corresponding category IDs are present.
- Use `owner` as the capability brand id.
- Use `count` for result totals.
- Use `task_category_id` and `goal_category_id` when the user selects a specific category entry from `/categories`.
- Use `task_subcategory_id` and `goal_subcategory_id` when the user selects a specific subcategory entry.

### Important behavior notes

- This endpoint is named `filter`, but it is also the list endpoint.
- `is_added` is only meaningful when `octo_head_brand_id` is provided.
- `agents`, `collab_communities`, and `knowledge_contributors` are counts derived by backend.
- `category=task|goal` is a type-level filter.
- `task_category_id` and `goal_category_id` are exact category filters.
- `task_subcategory_id` and `goal_subcategory_id` are exact subcategory filters.

## 2. Categories List API

### Request

`GET /categories`

Optional query params:

- `type`: `task` or `goal`

### Response shape

```ts
type CategoryListItem = {
  id: string;
  title: string;
  type: "task" | "goal";
  subcategories: {
    id: string;
    category_id: string;
    title: string;
  }[];
};

type CategoryListResponse = {
  status: "success";
  count: number;
  categories: CategoryListItem[];
};
```

### Example requests

```http
GET /categories
```

```http
GET /categories?type=task
```

### Example response

```json
{
  "status": "success",
  "count": 2,
  "categories": [
    {
      "id": "category-1",
      "title": "story creation",
      "type": "task",
      "subcategories": [
        {
          "id": "subcategory-1",
          "category_id": "category-1",
          "title": "kids story"
        },
        {
          "id": "subcategory-2",
          "category_id": "category-1",
          "title": "story planning"
        }
      ]
    },
    {
      "id": "category-2",
      "title": "audience growth",
      "type": "goal",
      "subcategories": [
        {
          "id": "subcategory-3",
          "category_id": "category-2",
          "title": "short reach"
        }
      ]
    }
  ]
}
```

### Frontend fetch helper

```ts
export async function getCapabilityCategories(
  type?: "task" | "goal",
  baseUrl = ""
): Promise<CategoryListResponse> {
  const search = new URLSearchParams();
  if (type) search.set("type", type);

  const suffix = search.toString() ? `?${search.toString()}` : "";
  const response = await fetch(`${baseUrl}/categories${suffix}`, {
    method: "GET",
    headers: { "Content-Type": "application/json" }
  });

  if (!response.ok) {
    throw new Error(`Failed to fetch categories: ${response.status}`);
  }

  return response.json();
}
```

### Recommended UI usage

- Use this endpoint to populate task/goal filter dropdowns.
- Use `type=task` and `type=goal` when you want separate task and goal pickers.
- Use the full unfiltered list if you want one combined category browser.
- Use nested `subcategories` to populate exact subcategory filters.
- Each subcategory already includes both:
  - `id`
  - `category_id`

## Example page flow

### Capability library page

1. Load categories with:
   - `GET /categories`
   - use nested `subcategories` for category/subcategory pickers
2. Load capabilities with:
   - `GET /capabilities/filter`
3. When a brand context exists, include:
   - `octo_head_brand_id=<brandId>`
4. When a specific category is selected, include:
   - `task_category_id=<selectedTaskCategoryId>` or
   - `goal_category_id=<selectedGoalCategoryId>`
5. When a specific subcategory is selected, include:
   - `task_subcategory_id=<selectedTaskSubcategoryId>` or
   - `goal_subcategory_id=<selectedGoalSubcategoryId>`
6. Render:
   - title
   - owner
   - count chips
   - category chips
   - add/remove state from `is_added`

### Example combined load

```ts
const [categoriesResponse, capabilitiesResponse] = await Promise.all([
  getCapabilityCategories(undefined, API_BASE_URL),
  getCapabilities(
    {
      octoHeadBrandId: brandId,
      titleContains: searchText || undefined,
      category: selectedCategory || undefined,
      taskCategoryId: selectedTaskCategoryId || undefined,
      taskSubcategoryId: selectedTaskSubcategoryId || undefined,
      goalCategoryId: selectedGoalCategoryId || undefined,
      goalSubcategoryId: selectedGoalSubcategoryId || undefined,
      sortBy: "created_at",
      sortOrder: "desc"
    },
    API_BASE_URL
  )
]);
```

## Error handling

- `500` from `/capabilities/filter` usually means capability collection is unavailable or query failed.
- `500` from `/categories` usually means category collection is unavailable or query failed.
- Treat both as standard retryable data-load errors in frontend.

## Current filtering support matrix

### Supported by backend

- capability title text search
- owner / brand filter
- task vs goal type filter
- exact `task_category_id`
- exact `task_subcategory_id`
- exact `goal_category_id`
- exact `goal_subcategory_id`
- counts and sorting
- `is_added` enrichment via `octo_head_brand_id`

### Not supported by backend yet

- filtering by category title instead of id

## Current route summary

- Capability list/filter: `GET /capabilities/filter`
- Categories list: `GET /categories`
