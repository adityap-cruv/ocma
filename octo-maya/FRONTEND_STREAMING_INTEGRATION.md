# Frontend Integration Guide: `/models/ask/stream` SSE

This guide explains how to integrate the streaming endpoint for a clean, realtime chat UX.

## Endpoint

- Method: `POST`
- URL: `/models/ask/stream`
- Content-Type: `application/json`
- Response Content-Type: `text/event-stream`

Request body:

```json
{
  "question": "Which models are best for coding under low cost?",
  "model": "openai/gpt-oss-120b",
  "history": [
    { "role": "user", "content": "..." },
    { "role": "assistant", "content": "..." }
  ]
}
```

## SSE Event Contract

The server emits these events in order as the run progresses:

- `start`
  - Payload:
  - `{"status":"started","model":"openai/gpt-oss-120b"}`
  - UX:
  - Create a new assistant message shell and mark as `streaming`.

- `status`
  - Payload:
  - `{"message":"Understanding your question"}`
  - UX:
  - Show a subtle status line under assistant bubble (spinner + short text).

- `token`
  - Payload:
  - `{"text":"partial text chunk"}`
  - UX:
  - Append incrementally to assistant message content.
  - Render markdown progressively if desired, or plain text while streaming.

- `tool_start`
  - Payload:
  - `{"tool":"run_sql_query","caption":"Comparing coding scores","iteration":1}`
  - UX:
  - Add a timeline step item.
  - Show only caption, never SQL.
  - Use icon: search/database pulse.

- `tool_result`
  - Payload success example:
  - `{"tool":"run_sql_query","caption":"Comparing coding scores","status":"ok","row_count":42,"truncated":false}`
  - Payload error example:
  - `{"tool":"run_sql_query","caption":"Checking recent activity","status":"error"}`
  - UX:
  - Mark related timeline step as success or error.
  - Show tiny metadata text like `42 rows`.

- `final`
  - Payload:
  - `{"text":"final assistant answer"}`
  - UX:
  - Replace/confirm streamed text with final content.
  - Freeze typing cursor.

- `error`
  - Payload:
  - `{"message":"human readable error"}`
  - UX:
  - Show inline error card in assistant thread.
  - Keep partial text if available.

- `done`
  - Payload success:
  - `{"status":"completed"}`
  - Payload failure:
  - `{"status":"failed"}`
  - UX:
  - Stop loading states and unlock input.

## Recommended UX Pattern

- Primary area:
  - assistant answer stream (`token`/`final`)
- Secondary area:
  - collapsible “Thinking” timeline using `status`, `tool_start`, `tool_result`
- Input behavior:
  - disable send while active
  - keep cancel button visible
- Completion behavior:
  - on `done`, re-enable input
  - auto-scroll only if user is near bottom

## Frontend State Model

Keep one run object per request:

```ts
type ToolStep = {
  id: string;
  caption: string;
  tool: string;
  iteration: number;
  status: "pending" | "ok" | "error";
  rowCount?: number;
  truncated?: boolean;
};

type StreamRunState = {
  status: "idle" | "streaming" | "completed" | "failed";
  model?: string;
  answerText: string;
  statusMessage?: string;
  toolSteps: ToolStep[];
  error?: string;
};
```

## Client Implementation (POST + SSE Parser)

Use `fetch` + `ReadableStream` because native `EventSource` only supports `GET`.

```ts
async function streamAsk(
  body: { question: string; model?: string; history?: Array<{ role: string; content: string }> },
  onEvent: (event: string, data: any) => void,
  signal?: AbortSignal
) {
  const res = await fetch("/models/ask/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });

  if (!res.ok || !res.body) {
    throw new Error(`Stream request failed: ${res.status}`);
  }

  const reader = res.body.getReader();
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
function handleStreamEvent(event: string, data: any, state: StreamRunState) {
  if (event === "start") {
    state.status = "streaming";
    state.model = data.model;
    return;
  }
  if (event === "status") {
    state.statusMessage = data.message;
    return;
  }
  if (event === "token") {
    state.answerText += data.text ?? "";
    return;
  }
  if (event === "tool_start") {
    state.toolSteps.push({
      id: `${data.iteration}-${state.toolSteps.length}`,
      caption: data.caption,
      tool: data.tool,
      iteration: data.iteration,
      status: "pending",
    });
    return;
  }
  if (event === "tool_result") {
    const step = [...state.toolSteps].reverse().find(
      (s) => s.caption === data.caption && s.tool === data.tool && s.status === "pending"
    );
    if (step) {
      step.status = data.status === "ok" ? "ok" : "error";
      step.rowCount = data.row_count;
      step.truncated = data.truncated;
    }
    return;
  }
  if (event === "final") {
    state.answerText = data.text ?? state.answerText;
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

## Reliability Notes

- Always handle `error` and `done` separately.
- Do not assume `final` always arrives before failures.
- Preserve partial `token` output when failures happen.
- Use `AbortController` to cancel a running stream.
- Keep server and client timeouts aligned for long-running questions.

