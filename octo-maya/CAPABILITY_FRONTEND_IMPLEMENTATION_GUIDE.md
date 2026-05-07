# Final Frontend Implementation Guide: Capability Generation and Save Flow

This document is the frontend contract for the capability creation flow currently exposed by the backend.

Patch note:

- `POST /capabilities/generate-draft` is no longer capability-only.
- The same streaming route can now return:
  - a capability draft flow
  - a natural model-related answer
  - a natural conversational answer
- Frontend must branch on the `final` payload shape instead of assuming every successful run ends in a draft.

It covers:

- request and response shapes
- all SSE event types
- parent and child tool event tagging
- draft widget trigger rules
- preview and save UX
- recommended frontend state model
- error handling expectations

## Overview

The capability flow has two backend APIs:

1. `POST /capabilities/generate-draft`
   - streaming
   - returns Server-Sent Events
   - does not persist anything
   - frontend holds the draft until user approval

2. `POST /capabilities/save-approved`
   - non-streaming JSON
   - persists the reviewed draft
   - creates or reuses taxonomy
   - creates agents
   - creates the capability

The generation flow is agentic:

- the parent capability planner streams reasoning
- the parent planner can call `ai_model_lookup`
- `ai_model_lookup` can emit nested child tool events from the model-selection agent
- once planning is done, the parent calls `render_capability`
- `render_capability` returns the final structured capability draft

But the route is now multi-purpose:

- if the user is asking to create a capability:
  - the parent plans
  - may call `ai_model_lookup`
  - then calls `render_capability`
  - returns a structured draft
- if the user is asking an LLM/model question:
  - the parent may call `ai_model_lookup`
  - then returns a normal assistant message
- if the user is making general conversation:
  - the parent may answer directly without tool use

Frontend should treat `render_capability` as the earliest reliable draft signal and `final` as the terminal confirmation.

## Endpoints

### `POST /capabilities/generate-draft`

Streams capability planning and draft generation over SSE.

Request:

```json
{
  "prompt": "basic image to kids story with single agent in very short prompts",
  "model": "openai/gpt-oss-120b"
}
```

Request fields:

- `prompt: string`
  - required
  - user intent for the capability
- `model: string`
  - optional in spirit, but currently sent by frontend
  - planner model ID for OpenRouter

Response:

- content type: `text/event-stream`
- events are streamed incrementally
- there is no normal JSON response body

### `POST /capabilities/save-approved`

Saves a frontend-reviewed draft after user approval.

Request:

```json
{
  "brand_id": "brand_123",
  "created_by": "user_123",
  "capability": {
    "title": "Image-to-Kids Story",
    "description": "Generate a brief, kid-friendly story from a single image.",
    "task": "image story",
    "sub_task": "short story",
    "goal": "kids story",
    "sub_goal": "simple narrative",
    "agent_orchestration_prompt": "User provides an image. The StoryCreator agent processes the image and returns a short children's story. The workflow is complete when the story text is returned.",
    "agents": [
      {
        "name": "StoryCreator",
        "description": "Creates a very short children's story from an image.",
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
  "capability_id": "67fe3d0f7c7f7c1234567890",
  "task_category": {
    "id": "67fe3d0f7c7f7c1234567001",
    "title": "image story",
    "type": "task",
    "reused": false
  },
  "task_subcategory": {
    "id": "67fe3d0f7c7f7c1234567002",
    "title": "short story",
    "category_id": "67fe3d0f7c7f7c1234567001",
    "reused": false
  },
  "goal_category": {
    "id": "67fe3d0f7c7f7c1234567003",
    "title": "kids story",
    "type": "goal",
    "reused": false
  },
  "goal_subcategory": {
    "id": "67fe3d0f7c7f7c1234567004",
    "title": "simple narrative",
    "category_id": "67fe3d0f7c7f7c1234567003",
    "reused": false
  },
  "agents": [
    {
      "id": "67fe3d0f7c7f7c1234567010",
      "name": "StoryCreator"
    }
  ],
  "octo_head": {
    "id": "67fe3d0f7c7f7c1234567020",
    "title": "Image-to-Kids Story",
    "capability_ids": ["67fe3d0f7c7f7c1234567890"],
    "reused": false
  }
}
```

## Data Types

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

export type GenerateDraftFinalMessage = {
  message: string;
  response_type: "message";
  source: "parent";
};

export type GenerateDraftFinalDraft = {
  draft: CapabilityDraft;
  source: "parent";
};

export type GenerateDraftFinalPayload =
  | GenerateDraftFinalMessage
  | GenerateDraftFinalDraft;

export type GenerateCapabilityDraftRequest = {
  prompt: string;
  model?: string;
};

export type SaveCapabilityDraftRequest = {
  brand_id: string;
  created_by: string;
  capability: CapabilityDraft;
};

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

export type SaveCapabilityDraftResponse = {
  status: "success";
  capability_id: string;
  task_category: SavedCategoryReference;
  task_subcategory: SavedSubcategoryReference;
  goal_category: SavedCategoryReference;
  goal_subcategory: SavedSubcategoryReference;
  agents: SavedAgentReference[];
  octo_head: {
    id: string;
    title: string;
    capability_ids: string[];
    reused: boolean;
  };
};
```

## SSE Event Contract

The `generate-draft` endpoint emits these event types:

- `start`
- `status`
- `reasoning`
- `tool_start`
- `tool_result`
- `final`
- `error`
- `done`

The stream may contain both parent and child tool events.

### Event Ordering

Typical successful order:

1. `start`
2. one or more `status`
3. zero or more `reasoning`
4. zero or more `tool_start`
5. zero or more `tool_result`
6. `final`
7. `done`

Important notes:

- `reasoning` can appear many times and is incremental
- `tool_start` and `tool_result` can be nested
- the draft may appear first in a successful parent `tool_result` for `render_capability`
- `final` can be either a draft confirmation or a normal assistant message
- `error` is usually followed by `done`

## Event Types

### `start`

Payload:

```json
{
  "status": "started",
  "model": "openai/gpt-oss-120b"
}
```

Meaning:

- a new generation run has started
- clear old draft state
- lock the generate button

Frontend action:

- set run state to `streaming`
- clear previous reasoning, tool steps, and errors

### `status`

Payload shape:

```json
{
  "message": "Understanding your request",
  "source": "parent"
}
```

Other real examples:

```json
{
  "message": "Selecting models before finalizing the draft",
  "source": "parent"
}
```

```json
{
  "message": "Evaluating model requirements",
  "source": "child",
  "parent_tool": "ai_model_lookup",
  "child_agent": "model_selection"
}
```

Meaning:

- current high-level step update

Frontend action:

- show as a small status line
- do not treat it as final

### `reasoning`

Payload shape:

```json
{
  "text": "We need to design exactly one new AI capability...",
  "iteration": 1,
  "source": "parent"
}
```

Meaning:

- token or fragment of planner reasoning
- designed for muted/collapsible UI

Frontend action:

- append `text` to a muted reasoning panel
- keep expanded while streaming
- collapse by default after draft is ready

Important note:

- reasoning is incremental text, not complete paragraphs
- frontend should append fragments in order

### `tool_start`

Parent `ai_model_lookup` example:

```json
{
  "tool": "ai_model_lookup",
  "caption": "I'm choosing a model for StoryCreator agent: create a short story from an image...",
  "iteration": 1,
  "source": "parent"
}
```

Parent `render_capability` example:

```json
{
  "tool": "render_capability",
  "caption": "I'm rendering the capability draft",
  "iteration": 2,
  "source": "parent"
}
```

Child tool example:

```json
{
  "tool": "run_mongo_query",
  "caption": "I'm checking model benchmarks",
  "iteration": 1,
  "source": "child",
  "parent_tool": "ai_model_lookup",
  "child_agent": "model_selection"
}
```

Meaning:

- a tool call started

Frontend action:

- add a timeline step with `pending` status
- nest child events visually under the parent tool if desired

### `tool_result`

Parent `ai_model_lookup` success:

```json
{
  "tool": "ai_model_lookup",
  "caption": "I'm choosing a model for StoryCreator agent: create a short story from an image...",
  "status": "ok",
  "primary_model": "openai/gpt-4o",
  "source": "parent"
}
```

Parent `render_capability` success:

```json
{
  "tool": "render_capability",
  "caption": "I'm rendering the capability draft",
  "status": "ok",
  "draft": {
    "title": "Image-to-Kids Story",
    "description": "Generate a brief, kid-friendly story from a single image.",
    "task": "image story",
    "sub_task": "short story",
    "goal": "kids story",
    "sub_goal": "simple narrative",
    "agent_orchestration_prompt": "User provides an image. The StoryCreator agent processes the image and returns a short children's story. The workflow is complete when the story text is returned.",
    "agents": [
      {
        "name": "StoryCreator",
        "description": "Creates a very short children's story from an image.",
        "modality": "image->text",
        "system_prompt": "Create a short, age-appropriate story from the image.",
        "llm_model": "openai/gpt-4o"
      }
    ]
  },
  "render_model": "openai/gpt-4o-mini",
  "source": "parent"
}
```

Child tool success:

```json
{
  "tool": "run_mongo_query",
  "caption": "I'm checking model benchmarks",
  "status": "ok",
  "row_count": 3,
  "truncated": false,
  "source": "child",
  "parent_tool": "ai_model_lookup",
  "child_agent": "model_selection"
}
```

Parent error example:

```json
{
  "tool": "render_capability",
  "caption": "I'm rendering the capability draft",
  "status": "error",
  "source": "parent"
}
```

Meaning:

- a tool call finished
- `status` is `ok` or `error`

Frontend action:

- update the matching pending tool step
- if `tool === "render_capability"` and `status === "ok"`, immediately populate the draft widget from `draft`

Important note:

- `tool_result` error payloads may not include a human-friendly `message`
- rely on the terminal `error` event for global error UI

### `final`

Capability draft payload:

```json
{
  "draft": {
    "title": "Image-to-Kids Story",
    "description": "Generate a brief, kid-friendly story from a single image.",
    "task": "image story",
    "sub_task": "short story",
    "goal": "kids story",
    "sub_goal": "simple narrative",
    "agent_orchestration_prompt": "User provides an image. The StoryCreator agent processes the image and returns a short children's story. The workflow is complete when the story text is returned.",
    "agents": [
      {
        "name": "StoryCreator",
        "description": "Creates a very short children's story from an image.",
        "modality": "image->text",
        "system_prompt": "Create a short, age-appropriate story from the image.",
        "llm_model": "openai/gpt-4o"
      }
    ]
  },
  "source": "parent"
}
```

Meaning:

- terminal draft confirmation for capability-creation flows

Frontend action:

- if draft widget was not already shown from `render_capability`, show it now
- collapse reasoning by default

Natural message payload:

```json
{
  "message": "For cheap multimodal options, start with gpt-4o-mini and compare it against your latency and quality needs.",
  "response_type": "message",
  "source": "parent"
}
```

Meaning:

- terminal natural-language answer
- this is not a capability draft

Frontend action:

- render the message in the normal assistant response area
- do not open the capability draft widget
- keep reasoning collapsed if desired

### `error`

Payload:

```json
{
  "message": "Model provider request failed"
}
```

Other examples:

```json
{
  "message": "Capability generation exceeded 300 seconds"
}
```

```json
{
  "message": "Max iterations reached without a final answer"
}
```

Meaning:

- run-level error

Frontend action:

- show an inline error
- keep partial timeline and reasoning visible
- do not discard a draft that was already successfully rendered unless product wants that behavior

### `done`

Success:

```json
{
  "status": "completed"
}
```

Failure:

```json
{
  "status": "failed"
}
```

Meaning:

- terminal event
- no more events should be expected

Frontend action:

- stop loading state
- unlock generate CTA

## Event Tagging Rules

Frontend should use these tags to distinguish event sources.

### Parent events

Parent planner events include:

```json
{
  "source": "parent"
}
```

These belong to the top-level capability planning flow.

### Child events

Nested events include:

```json
{
  "source": "child",
  "parent_tool": "ai_model_lookup",
  "child_agent": "model_selection"
}
```

Meaning:

- `source: "child"`
  - event came from a nested worker
- `parent_tool`
  - which parent tool triggered the nested worker
- `child_agent`
  - specific nested agent name

Current nested worker:

- `child_agent: "model_selection"`

Current nested child tool:

- `tool: "run_mongo_query"`

## Recommended Frontend State

```ts
type ToolStep = {
  id: string;
  caption: string;
  tool: string;
  iteration: number;
  status: "pending" | "ok" | "error";
  source: "parent" | "child";
  parentTool?: string;
  childAgent?: string;
  primaryModel?: string;
  renderModel?: string;
  rowCount?: number;
  truncated?: boolean;
};

type CapabilityDraftRunState = {
  status: "idle" | "streaming" | "completed" | "failed";
  model?: string;
  statusMessage?: string;
  reasoningText: string;
  reasoningCollapsed: boolean;
  toolSteps: ToolStep[];
  draft: CapabilityDraft | null;
  message: string | null;
  finalResponseType?: "draft" | "message";
  error?: string;
  showDraftWidget: boolean;
  lastDraftSource?: "render_capability" | "final";
};
```

## Draft Widget Trigger

Preferred trigger:

```ts
if (
  event === "tool_result" &&
  data.source === "parent" &&
  data.tool === "render_capability" &&
  data.status === "ok" &&
  data.draft
) {
  state.draft = data.draft;
  state.showDraftWidget = true;
  state.lastDraftSource = "render_capability";
}
```

Fallback trigger:

```ts
if (event === "final" && data.draft) {
  state.draft = data.draft;
  state.showDraftWidget = true;
  state.lastDraftSource = "final";
}
```

Why:

- `render_capability` gives the earliest stable draft for the UI
- `final` is the terminal confirmation

## Streaming Client Helper

Use `fetch` plus `ReadableStream`. Native `EventSource` does not support `POST`.

```ts
export async function streamCapabilityDraft(
  body: GenerateCapabilityDraftRequest,
  onEvent: (event: string, data: any) => void,
  signal?: AbortSignal
) {
  const response = await fetch("/capabilities/generate-draft", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });

  if (!response.ok || !response.body) {
    const errorText = await response.text();
    throw new Error(`Failed to generate capability draft: ${errorText}`);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  while (true) {
    const { value, done } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const chunks = buffer.split("\n\n");
    buffer = chunks.pop() ?? "";

    for (const chunk of chunks) {
      let event = "message";
      let dataText = "";

      for (const line of chunk.split("\n")) {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        if (line.startsWith("data:")) dataText += line.slice(5).trim();
      }

      if (!dataText) continue;

      try {
        onEvent(event, JSON.parse(dataText));
      } catch {
        onEvent("error", { message: "Malformed stream payload" });
      }
    }
  }
}
```

## Event Handling Example

```ts
export function handleCapabilityDraftEvent(
  event: string,
  data: any,
  state: CapabilityDraftRunState
) {
  if (event === "start") {
    state.status = "streaming";
    state.model = data.model;
    state.statusMessage = undefined;
    state.reasoningText = "";
    state.reasoningCollapsed = false;
    state.toolSteps = [];
    state.draft = null;
    state.message = null;
    state.finalResponseType = undefined;
    state.error = undefined;
    state.showDraftWidget = false;
    state.lastDraftSource = undefined;
    return;
  }

  if (event === "status") {
    state.statusMessage = data.message;
    return;
  }

  if (event === "reasoning") {
    state.reasoningText += data.text ?? "";
    return;
  }

  if (event === "tool_start") {
    state.toolSteps.push({
      id: `${data.source}-${data.iteration}-${state.toolSteps.length}`,
      caption: data.caption,
      tool: data.tool,
      iteration: data.iteration,
      status: "pending",
      source: data.source === "child" ? "child" : "parent",
      parentTool: data.parent_tool,
      childAgent: data.child_agent,
    });
    return;
  }

  if (event === "tool_result") {
    const step = [...state.toolSteps].reverse().find(
      (item) =>
        item.tool === data.tool &&
        item.caption === data.caption &&
        item.status === "pending" &&
        item.source === (data.source === "child" ? "child" : "parent")
    );

    if (step) {
      step.status = data.status === "ok" ? "ok" : "error";
      step.primaryModel = data.primary_model;
      step.renderModel = data.render_model;
      step.rowCount = data.row_count;
      step.truncated = data.truncated;
    }

    if (
      data.source === "parent" &&
      data.tool === "render_capability" &&
      data.status === "ok" &&
      data.draft
    ) {
      state.draft = data.draft;
      state.showDraftWidget = true;
      state.lastDraftSource = "render_capability";
      state.reasoningCollapsed = true;
    }
    return;
  }

  if (event === "final") {
    if (data.draft) {
      state.draft = data.draft;
      state.message = null;
      state.finalResponseType = "draft";
      state.showDraftWidget = true;
      state.lastDraftSource = "final";
    } else {
      state.draft = null;
      state.message = data.message ?? "";
      state.finalResponseType = "message";
      state.showDraftWidget = false;
      state.lastDraftSource = undefined;
    }
    state.reasoningCollapsed = true;
    return;
  }

  if (event === "error") {
    state.status = "failed";
    state.error = data.message ?? "Unknown error";
    return;
  }

  if (event === "done") {
    state.status = data.status === "completed" ? "completed" : "failed";
  }
}
```

## Preview and Add Capability UX

After draft is available:

- show capability preview card
- show editable form
- keep reasoning collapsed by default
- keep tool timeline visible

Recommended preview content:

- title
- description
- task chip
- sub-task chip
- goal chip
- sub-goal chip
- orchestration prompt preview
- list of agents:
  - name
  - description
  - modality
  - llm model

Recommended actions:

- `Edit`
  - keep the user in the draft editor
- `Add Capability`
  - call `POST /capabilities/save-approved`

Example handler:

```ts
async function onAddCapability(
  brandId: string,
  createdBy: string,
  draft: CapabilityDraft
) {
  return saveApprovedCapability({
    brand_id: brandId,
    created_by: createdBy,
    capability: draft,
  });
}
```

Suggested button UX:

- label: `Add Capability`
- while saving:
  - disable button
  - show `Adding...`
- on success:
  - show returned `capability_id`
  - optionally navigate to detail page
- on error:
  - keep the preview visible
  - show inline error near CTA

## Patch Integration Checklist

Frontend patch required:

1. Update the `final` event handler.
   - If `data.draft` exists, keep the current capability-draft flow.
   - If `data.message` exists, render a normal assistant reply and skip draft UI.

2. Add message state beside draft state.
   - Do not overload `draft` with freeform text.
   - Keep `message` and `draft` separate in state.

3. Only open the capability preview widget when:
   - `tool_result.tool === "render_capability"` with `status === "ok"` and `draft`
   - or `final.draft` exists

4. Do not assume every successful run calls `render_capability`.
   - model questions and general conversation may complete with no `render_capability` tool call
   - they may also complete with no tool calls at all

5. Keep the muted reasoning panel and tool timeline reusable across all three modes.
   - capability creation
   - model Q&A
   - general chat

6. Branch the main content area by final response type.
   - `draft`: show draft widget and Add Capability CTA
   - `message`: show normal assistant bubble/card, no Add Capability CTA

Minimal UI branch example:

```ts
if (state.finalResponseType === "draft" && state.draft) {
  return <CapabilityDraftWidget draft={state.draft} />;
}

if (state.finalResponseType === "message" && state.message) {
  return <AssistantMessage text={state.message} />;
}

return null;
```

## Save Helper

```ts
export async function saveApprovedCapability(
  body: SaveCapabilityDraftRequest
): Promise<SaveCapabilityDraftResponse> {
  const response = await fetch("/capabilities/save-approved", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

  if (!response.ok) {
    const errorText = await response.text();
    throw new Error(`Failed to save capability: ${errorText}`);
  }

  return response.json();
}
```

## Validation Rules To Mirror In Frontend

Frontend should mirror backend validation before save:

- `prompt` is required for generation
- `title` must be non-empty
- `description` must be non-empty
- `agent_orchestration_prompt` must be non-empty
- `task`, `sub_task`, `goal`, `sub_goal`
  - must be non-empty
  - must be at most 3 words
- `agents`
  - must contain at least one agent
- each agent:
  - `name` required
  - `description` required
  - `modality` required
  - `system_prompt` required
  - `llm_model` required

Recommended frontend-only checks:

- show agent count
- highlight duplicate empty agent names
- warn if user removes all agents

## Error Handling Guidance

### Stream setup errors

Examples:

- CORS failure
- backend unavailable
- non-200 HTTP response before stream starts

Frontend action:

- show blocking inline error
- keep generate button enabled for retry

### Mid-stream errors

Example source:

- `error` event from backend

Frontend action:

- preserve received reasoning and tool timeline
- keep any already rendered draft visible
- mark run as failed

### Save errors

Frontend action:

- keep draft and preview on screen
- keep user edits intact
- show inline save error near CTA

## Recommended UX Flow

1. User enters capability intent.
2. Frontend starts `streamCapabilityDraft(...)`.
3. Show:
   - status pill
   - muted reasoning panel
   - parent and child tool timeline
4. When parent `render_capability` succeeds:
   - show draft widget immediately
5. When `final` arrives:
   - if it contains `draft`, confirm the same draft
   - if it contains `message`, render a normal assistant reply
   - collapse reasoning by default
6. Let the user edit the draft.
7. On approval, call `save-approved`.
8. Show success state or navigate.

## Important Notes

- `generate-draft` is streaming only
- do not expect a normal JSON response from `generate-draft`
- use `fetch`, not native `EventSource`, because this is a `POST`
- parent and child tool events share one SSE connection
- child events are telemetry only
- the real saved draft comes from parent `render_capability` and `final`
- some successful runs will not produce a draft at all
- `final.message` means the route answered naturally and no capability should be saved
- `brand_id` and `created_by` are currently frontend-supplied
- backend does not persist drafts before approval
- repeated save calls will create new capability and agent records, while taxonomy may be reused
