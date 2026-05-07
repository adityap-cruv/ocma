# MongoDB Collection Reference for AI Model Queries

## How the data gets here

The query target is the MongoDB collection `ai-models-filtered`.

This collection stores one document per model. Each document follows the nested `ModelOutput` Pydantic schema defined in `pydantic_models_from_schema.py`.

In this collection:

- fields are **not flattened into dot-named columns**
- arrays remain real MongoDB arrays
- nested objects remain real MongoDB subdocuments
- query requests should use **MongoDB `find()` or `aggregate()`** syntax

Use the MongoDB collection directly for all read queries.

---

## Collection: `ai-models-filtered`

**One document = one AI model**

Top-level document shape:

```javascript
{
  id: string,
  base: {
    id: string,
    canonical_slug: string,
    name: string,
    created: number,
    pricing: {...},
    context_length: number,
    architecture: {...},
    top_provider: {...},
    per_request_limits: any | null,
    supported_parameters: string[],
    default_parameters: {...} | null,
    hugging_face_id: string | null,
    description: string,
    expiration_date: string | null
  },
  benchmark: {
    data: [BenchmarkItem, ...]
  },
  endpoints: {
    data: {
      id: string,
      name: string,
      created: number,
      description: string,
      architecture: {...},
      endpoints: [EndpointItem, ...]
    }
  },
  activity: {
    data: {
      top_apps: [ActivityTopApp, ...],
      top_apps_chart: [ActivityChartEntry, ...]
    }
  } | null,
  providers: {
    data: [ProviderItem, ...]
  } | null
}
```

Use `id` as the stable model identifier in queries.

---

## Top-Level Fields

| Field | Type | Description |
|------|------|-------------|
| `id` | string | OpenRouter model slug, e.g. `openai/gpt-4o` |
| `base` | object | Core model metadata |
| `benchmark` | object | Benchmark results |
| `endpoints` | object | Endpoint metadata and per-provider endpoint list |
| `activity` | object or null | Usage/activity data |
| `providers` | object or null | Provider metadata |

---

## `base` Object

### Identity and Metadata

| Field Path | Type | Description |
|-----------|------|-------------|
| `base.id` | string | Usually same as top-level `id` |
| `base.canonical_slug` | string | Canonical model slug |
| `base.name` | string | Human-readable model name |
| `base.created` | number | Unix timestamp in seconds |
| `base.description` | string | Model description |
| `base.context_length` | number | Maximum context window |
| `base.hugging_face_id` | string or null | HuggingFace model id |
| `base.expiration_date` | string or null | Expiration date |

### `base.pricing`

> Most pricing fields are stored as **strings**, not numbers. Use `$toDouble` when sorting or comparing.

| Field Path | Type |
|-----------|------|
| `base.pricing.prompt` | string |
| `base.pricing.completion` | string |
| `base.pricing.request` | string or null |
| `base.pricing.image` | string or null |
| `base.pricing.image_token` | string or null |
| `base.pricing.image_output` | string or null |
| `base.pricing.audio` | string or null |
| `base.pricing.audio_output` | string or null |
| `base.pricing.input_audio_cache` | string or null |
| `base.pricing.web_search` | string or null |
| `base.pricing.internal_reasoning` | string or null |
| `base.pricing.input_cache_read` | string or null |
| `base.pricing.input_cache_write` | string or null |
| `base.pricing.discount` | number or null |

### `base.architecture`

| Field Path | Type | Description |
|-----------|------|-------------|
| `base.architecture.modality` | string | e.g. `text->text`, `text+image->text` |
| `base.architecture.input_modalities` | string[] | Input modalities |
| `base.architecture.output_modalities` | string[] | Output modalities |
| `base.architecture.tokenizer` | string | Tokenizer name |
| `base.architecture.instruct_type` | string or null | Instruction format |

### `base.top_provider`

| Field Path | Type |
|-----------|------|
| `base.top_provider.is_moderated` | boolean |
| `base.top_provider.context_length` | number or null |
| `base.top_provider.max_completion_tokens` | number or null |

### `base.default_parameters`

| Field Path | Type |
|-----------|------|
| `base.default_parameters.temperature` | number or null |
| `base.default_parameters.top_p` | number or null |
| `base.default_parameters.frequency_penalty` | number or null |

### Other `base` fields

| Field Path | Type |
|-----------|------|
| `base.per_request_limits` | any or null |
| `base.supported_parameters` | string[] |

---

## `benchmark.data` Array

`benchmark.data` is an array of benchmark entries.

Each item may look like:

```javascript
{
  aa_id: string | null,
  aa_slug: string | null,
  aa_name: string | null,
  permaslug: string | null,
  openrouter_slug: string | null,
  heuristic_openrouter_slug: string | null,
  last_updated_at: number | null,
  benchmark_data: {
    model_type: string | null,
    evaluations: {
      artificial_analysis_intelligence_index: number | null,
      artificial_analysis_coding_index: number | null,
      artificial_analysis_agentic_index: number | null,
      gdpval_aa: number | null,
      aa_omniscience_accuracy: number | null,
      aa_omniscience_non_hallucination_rate: number | null,
      lcr: number | null,
      ifbench: number | null,
      gpqa: number | null,
      hle: number | null,
      scicode: number | null,
      terminalbench_hard: number | null,
      critpt: number | null,
      tau2: number | null
    }
  },
  percentiles: {
    intelligence_percentile: number | null,
    coding_percentile: number | null,
    agentic_percentile: number | null
  }
}
```

---

## `endpoints.data` Object

### Scalar metadata

| Field Path | Type |
|-----------|------|
| `endpoints.data.id` | string |
| `endpoints.data.name` | string |
| `endpoints.data.created` | number |
| `endpoints.data.description` | string |
| `endpoints.data.architecture.tokenizer` | string |
| `endpoints.data.architecture.instruct_type` | string or null |
| `endpoints.data.architecture.modality` | string |
| `endpoints.data.architecture.input_modalities` | string[] |
| `endpoints.data.architecture.output_modalities` | string[] |

### `endpoints.data.endpoints` Array

Each item may look like:

```javascript
{
  name: string | null,
  model_id: string | null,
  model_name: string | null,
  context_length: number | null,
  pricing: {
    prompt: string | null,
    completion: string | null,
    request: string | null,
    image: string | null,
    image_token: string | null,
    image_output: string | null,
    audio: string | null,
    audio_output: string | null,
    input_audio_cache: string | null,
    web_search: string | null,
    internal_reasoning: string | null,
    input_cache_read: string | null,
    input_cache_write: string | null,
    discount: number | null
  },
  provider_name: string | null,
  tag: string | null,
  quantization: string | null,
  max_completion_tokens: number | null,
  max_prompt_tokens: number | null,
  supported_parameters: string[] | null,
  uptime_last_30m: number | null,
  supports_implicit_caching: boolean | null,
  latency_last_30m: {
    p50: number | null,
    p75: number | null,
    p90: number | null,
    p99: number | null
  } | null,
  throughput_last_30m: {
    p50: number | null,
    p75: number | null,
    p90: number | null,
    p99: number | null
  } | null,
  status: number | null
}
```

---

## `activity.data` Object

### `activity.data.top_apps`

```javascript
{
  app_id: number | null,
  total_tokens: string | null,
  total_requests: number | null,
  rank: number | null,
  app: {
    id: number | null,
    created_at: string | null,
    description: string | null,
    title: string | null,
    main_url: string | null,
    origin_url: string | null,
    source_code_url: string | null,
    icon_class_name: string | null,
    favicon_url: string | null,
    categories: string[] | null
  } | null
}
```

### `activity.data.top_apps_chart`

```javascript
{
  date: string | null,
  model_permaslug: string | null,
  variant: string | null,
  variant_permaslug: string | null,
  total_completion_tokens: number | null,
  total_prompt_tokens: number | null,
  total_native_tokens_reasoning: number | null,
  total_native_tokens_cached: number | null,
  count: number | null,
  num_media_prompt: number | null,
  num_media_completion: number | null,
  num_audio_prompt: number | null,
  total_tool_calls: number | null,
  requests_with_tool_call_errors: number | null
}
```

---

## `providers.data` Array

Each item may look like:

```javascript
{
  name: string | null,
  displayName: string | null,
  slug: string | null,
  baseUrl: string | null,
  dataPolicy: {
    training: boolean | null,
    trainingOpenRouter: boolean | null,
    retainsPrompts: boolean | null,
    canPublish: boolean | null,
    termsOfServiceURL: string | null,
    privacyPolicyURL: string | null,
    requiresUserIDs: boolean | null
  } | null,
  headquarters: string | null,
  datacenters: string[] | null,
  regionOverrides: object | null,
  hasChatCompletions: boolean | null,
  hasCompletions: boolean | null,
  isAbortable: boolean | null,
  moderationRequired: boolean | null,
  editors: any[] | null,
  owners: any[] | null,
  adapterName: string | null,
  statusPageUrl: string | null,
  byokEnabled: boolean | null,
  icon: {
    url: string | null,
    className: string | null
  } | null,
  ignoredProviderModels: string[] | null,
  sendClientIp: boolean | null,
  pricingStrategy: string | null
}
```

---

## Modality Reference

`base.architecture.modality` follows `inputs->outputs`.

| Value | Meaning |
|-------|---------|
| `text->text` | Text-only LLM |
| `text+image->text` | Vision model |
| `text+image->text+image` | Vision plus image output |
| `text+image+file->text` | Vision plus file understanding |
| `text+image+file+audio->text` | Multimodal input |
| `text+image+file+audio+video->text` | Full multimodal input |
| `text+image+file+audio+video->text+image` | Full multimodal input plus image output |
| `text+audio->text` | Audio input |
| `text+audio->text+audio` | Audio input and output |
| `text+file->text` | File/document input |

---

## Query Patterns

### Pattern 1 — Simple scalar filter with `find()`

```javascript
// Models with context > 100k
 db["ai-models-filtered"].find(
  { "base.context_length": { $gt: 100000 } },
  { _id: 0, id: 1, "base.name": 1, "base.context_length": 1 }
).sort({ "base.context_length": -1 })

// Vision-capable models
 db["ai-models-filtered"].find(
  { "base.architecture.modality": /image/ },
  { _id: 0, id: 1, "base.name": 1, "base.architecture.modality": 1 }
)

// Models that support tools
 db["ai-models-filtered"].find(
  { "base.supported_parameters": "tools" },
  { _id: 0, id: 1, "base.name": 1, "base.supported_parameters": 1 }
)
```

### Pattern 2 — Price comparisons with `aggregate()`

Use aggregation when comparing pricing because prices are strings.

```javascript
db["ai-models-filtered"].aggregate([
  {
    $match: {
      "base.architecture.modality": "text->text",
      "base.pricing.prompt": { $ne: null }
    }
  },
  {
    $addFields: {
      prompt_price: { $toDouble: "$base.pricing.prompt" }
    }
  },
  { $match: { prompt_price: { $gt: 0 } } },
  {
    $project: {
      _id: 0,
      id: 1,
      name: "$base.name",
      prompt_price: 1,
      context_length: "$base.context_length"
    }
  },
  { $sort: { prompt_price: 1 } },
  { $limit: 10 }
])
```

### Pattern 3 — Expand endpoint array with `$unwind`

```javascript
db["ai-models-filtered"].aggregate([
  { $unwind: "$endpoints.data.endpoints" },
  {
    $project: {
      _id: 0,
      id: 1,
      name: "$base.name",
      provider: "$endpoints.data.endpoints.provider_name",
      quantization: "$endpoints.data.endpoints.quantization",
      context_length: "$endpoints.data.endpoints.context_length",
      prompt_price: {
        $cond: [
          { $ne: ["$endpoints.data.endpoints.pricing.prompt", null] },
          { $toDouble: "$endpoints.data.endpoints.pricing.prompt" },
          null
        ]
      },
      completion_price: {
        $cond: [
          { $ne: ["$endpoints.data.endpoints.pricing.completion", null] },
          { $toDouble: "$endpoints.data.endpoints.pricing.completion" },
          null
        ]
      },
      latency_p50: "$endpoints.data.endpoints.latency_last_30m.p50",
      throughput_p50: "$endpoints.data.endpoints.throughput_last_30m.p50"
    }
  }
])
```

### Pattern 4 — Correlated array conditions with `$elemMatch`

Use `$elemMatch` when multiple conditions must apply to the **same** endpoint or benchmark item.

```javascript
// Models with an endpoint that is both fp8 and has prompt price <= 0.000002
db["ai-models-filtered"].find(
  {
    "endpoints.data.endpoints": {
      $elemMatch: {
        quantization: "fp8",
        "pricing.prompt": "0.000002"
      }
    }
  },
  { _id: 0, id: 1, "base.name": 1 }
)
```

### Pattern 5 — Benchmark ranking

```javascript
db["ai-models-filtered"].aggregate([
  { $unwind: "$benchmark.data" },
  {
    $match: {
      "benchmark.data.benchmark_data.evaluations.artificial_analysis_intelligence_index": { $ne: null }
    }
  },
  {
    $project: {
      _id: 0,
      id: 1,
      name: "$base.name",
      aa_name: "$benchmark.data.aa_name",
      intelligence: "$benchmark.data.benchmark_data.evaluations.artificial_analysis_intelligence_index",
      coding: "$benchmark.data.benchmark_data.evaluations.artificial_analysis_coding_index",
      intelligence_percentile: "$benchmark.data.percentiles.intelligence_percentile"
    }
  },
  { $sort: { intelligence: -1 } },
  { $limit: 10 }
])
```

### Pattern 6 — Activity totals

```javascript
db["ai-models-filtered"].aggregate([
  { $match: { activity: { $ne: null } } },
  { $unwind: "$activity.data.top_apps_chart" },
  {
    $group: {
      _id: "$id",
      name: { $first: "$base.name" },
      total_requests: { $sum: "$activity.data.top_apps_chart.count" },
      total_prompt_tokens: { $sum: "$activity.data.top_apps_chart.total_prompt_tokens" }
    }
  },
  { $sort: { total_requests: -1 } },
  { $limit: 10 },
  {
    $project: {
      _id: 0,
      id: "$_id",
      name: 1,
      total_requests: 1,
      total_prompt_tokens: 1
    }
  }
])
```

### Pattern 7 — Top apps for a specific model

```javascript
db["ai-models-filtered"].aggregate([
  { $match: { id: "openai/gpt-4o" } },
  { $unwind: "$activity.data.top_apps" },
  {
    $project: {
      _id: 0,
      id: 1,
      rank: "$activity.data.top_apps.rank",
      app_title: "$activity.data.top_apps.app.title",
      total_requests: "$activity.data.top_apps.total_requests",
      total_tokens: "$activity.data.top_apps.total_tokens"
    }
  },
  { $sort: { rank: 1 } }
])
```

### Pattern 8 — Provider data policy

```javascript
db["ai-models-filtered"].aggregate([
  { $match: { providers: { $ne: null } } },
  { $unwind: "$providers.data" },
  {
    $match: {
      $or: [
        { "providers.data.dataPolicy.training": false },
        { "providers.data.dataPolicy.training": null }
      ]
    }
  },
  {
    $project: {
      _id: 0,
      id: 1,
      name: "$base.name",
      provider: "$providers.data.name",
      training: "$providers.data.dataPolicy.training",
      retainsPrompts: "$providers.data.dataPolicy.retainsPrompts"
    }
  }
])
```

### Pattern 9 — Combined scalar + array filter

```javascript
db["ai-models-filtered"].aggregate([
  {
    $match: {
      "base.architecture.modality": /image/,
      "base.context_length": { $gt: 128000 }
    }
  },
  { $unwind: "$endpoints.data.endpoints" },
  {
    $match: {
      "endpoints.data.endpoints.quantization": "fp8",
      "endpoints.data.endpoints.pricing.prompt": { $ne: null }
    }
  },
  {
    $addFields: {
      prompt_price: { $toDouble: "$endpoints.data.endpoints.pricing.prompt" }
    }
  },
  {
    $project: {
      _id: 0,
      id: 1,
      name: "$base.name",
      context_length: "$base.context_length",
      provider: "$endpoints.data.endpoints.provider_name",
      quantization: "$endpoints.data.endpoints.quantization",
      prompt_price: 1
    }
  },
  { $sort: { prompt_price: 1 } },
  { $limit: 5 }
])
```

---

## Critical Rules

1. Query the MongoDB collection **`ai-models-filtered`**.
2. Use **MongoDB dot notation** for nested fields, e.g. `base.pricing.prompt`, `endpoints.data.endpoints.provider_name`.
3. Prices are mostly stored as **strings**. Use `$toDouble` before numeric sorting or comparison.
4. Arrays stay as arrays. Use:
   - `find()` for simple existence/value matches
   - `$elemMatch` for correlated conditions on one array item
   - `$unwind` for per-item analysis and ranking
5. `activity` and `providers` may be `null`. Guard with `$match: { activity: { $ne: null } }` or similar before unwinding.
6. Prefer querying by `id` rather than `_id`.
7. Use **read-only** queries only: `find()` and `aggregate()`.
8. Project only the fields needed for the answer.
