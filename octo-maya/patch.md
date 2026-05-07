# Frontend Patch: Mixed `generate-draft` Responses

This patch documents the frontend changes required after `POST /capabilities/generate-draft` was expanded beyond capability creation.

## What Changed

The same SSE route can now end in one of two successful shapes:

1. Capability draft flow
   - used when the user is asking to create a capability
   - final payload contains `draft`

2. Natural assistant reply flow
   - used for LLM/model questions or general conversation
   - final payload contains `message`

Frontend must no longer assume every successful run ends in a capability draft.

## Final Event Shapes

Capability draft:

```json
{
  "draft": {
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

Natural reply:

```json
{
  "message": "For cheaper multimodal options, start with gpt-4o-mini and compare it against your latency and quality targets.",
  "response_type": "message",
  "source": "parent"
}
```

## Required Frontend Changes

1. Add separate state for `message`
   - do not overload draft state with freeform text

2. Track final response type
   - `draft`
   - `message`

3. Only show the capability preview widget when a draft exists

4. Only show `Add Capability` when a draft exists

5. Do not assume `render_capability` will always run
   - model Q&A and general chat may complete with no capability tool calls

## Suggested State Patch

```ts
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

## Event Handler Patch

```ts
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
```

## Render Branch Patch

```tsx
if (state.finalResponseType === "draft" && state.draft) {
  return <CapabilityDraftWidget draft={state.draft} />;
}

if (state.finalResponseType === "message" && state.message) {
  return <AssistantMessage text={state.message} />;
}

return null;
```

## Tool Handling Rule

Keep the existing `render_capability` success behavior:

```ts
if (
  event === "tool_result" &&
  data.source === "parent" &&
  data.tool === "render_capability" &&
  data.status === "ok" &&
  data.draft
) {
  state.draft = data.draft;
  state.message = null;
  state.finalResponseType = "draft";
  state.showDraftWidget = true;
  state.lastDraftSource = "render_capability";
  state.reasoningCollapsed = true;
}
```

This is still the earliest stable draft trigger.

## UX Rules

- Capability creation:
  - show reasoning
  - show tool timeline
  - show draft widget
  - show `Add Capability`

- Model question:
  - show reasoning
  - show tool timeline if any
  - show normal assistant response
  - no `Add Capability`

- General conversation:
  - show reasoning if streamed
  - show normal assistant response
  - no `Add Capability`

## No Backend Save Change

`POST /capabilities/save-approved` is unchanged.

Only call it when:

- `finalResponseType === "draft"`
- `draft != null`

