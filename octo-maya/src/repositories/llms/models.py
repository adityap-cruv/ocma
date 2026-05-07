from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote, urlparse

from pydantic import BaseModel, Field, model_validator

OPENROUTER_BASE_URL = "https://openrouter.ai"
OPENROUTER_ICON_PROXY_PATH = "/models/proxy"


class BasePricing(BaseModel):
    prompt: str
    completion: str
    request: Optional[str] = None
    image: Optional[str] = None
    image_token: Optional[str] = None
    image_output: Optional[str] = None
    audio: Optional[str] = None
    audio_output: Optional[str] = None
    input_audio_cache: Optional[str] = None
    web_search: Optional[str] = None
    internal_reasoning: Optional[str] = None
    input_cache_read: Optional[str] = None
    input_cache_write: Optional[str] = None
    discount: Optional[float] = None


class BaseArchitecture(BaseModel):
    modality: str
    input_modalities: List[str]
    output_modalities: List[str]
    tokenizer: str
    instruct_type: Optional[str] = None


class TopProvider(BaseModel):
    is_moderated: bool
    context_length: Optional[float] = None
    max_completion_tokens: Optional[float] = None


class DefaultParameters(BaseModel):
    temperature: Optional[float] = None
    top_p: Optional[float] = None
    frequency_penalty: Optional[float] = None


class BaseModelData(BaseModel):
    id: str
    canonical_slug: str
    name: str
    created: float
    pricing: BasePricing
    context_length: float
    architecture: BaseArchitecture
    top_provider: TopProvider
    per_request_limits: Optional[Any] = None
    supported_parameters: List[str]
    default_parameters: Optional[DefaultParameters] = None
    hugging_face_id: Optional[str] = None
    description: str
    expiration_date: Optional[str] = None


class BenchmarkEvaluations(BaseModel):
    artificial_analysis_intelligence_index: Optional[float] = None
    artificial_analysis_coding_index: Optional[float] = None
    artificial_analysis_agentic_index: Optional[float] = None
    gdpval_aa: Optional[float] = None
    aa_omniscience_accuracy: Optional[float] = None
    aa_omniscience_non_hallucination_rate: Optional[float] = None
    lcr: Optional[float] = None
    ifbench: Optional[float] = None
    gpqa: Optional[float] = None
    hle: Optional[float] = None
    scicode: Optional[float] = None
    terminalbench_hard: Optional[float] = None
    critpt: Optional[float] = None
    tau2: Optional[float] = None


class BenchmarkData(BaseModel):
    model_type: Optional[str] = None
    evaluations: Optional[BenchmarkEvaluations] = None


class BenchmarkPercentiles(BaseModel):
    intelligence_percentile: Optional[int] = None
    coding_percentile: Optional[int] = None
    agentic_percentile: Optional[int] = None


class BenchmarkItem(BaseModel):
    aa_id: Optional[str] = None
    aa_slug: Optional[str] = None
    aa_name: Optional[str] = None
    permaslug: Optional[str] = None
    openrouter_slug: Optional[str] = None
    heuristic_openrouter_slug: Optional[str] = None
    benchmark_data: Optional[BenchmarkData] = None
    last_updated_at: Optional[int] = None
    percentiles: Optional[BenchmarkPercentiles] = None


class BenchmarkBlock(BaseModel):
    data: List[BenchmarkItem]


class EndpointPricing(BaseModel):
    prompt: Optional[str] = None
    completion: Optional[str] = None
    request: Optional[str] = None
    image: Optional[str] = None
    image_token: Optional[str] = None
    image_output: Optional[str] = None
    audio: Optional[str] = None
    audio_output: Optional[str] = None
    input_audio_cache: Optional[str] = None
    web_search: Optional[str] = None
    internal_reasoning: Optional[str] = None
    input_cache_read: Optional[str] = None
    input_cache_write: Optional[str] = None
    discount: Optional[float] = None


class LatencyStats(BaseModel):
    p50: Optional[float] = None
    p75: Optional[float] = None
    p90: Optional[float] = None
    p99: Optional[float] = None


class ThroughputStats(BaseModel):
    p50: Optional[float] = None
    p75: Optional[float] = None
    p90: Optional[float] = None
    p99: Optional[float] = None


class EndpointItem(BaseModel):
    name: Optional[str] = None
    model_id: Optional[str] = None
    model_name: Optional[str] = None
    context_length: Optional[float] = None
    pricing: Optional[EndpointPricing] = None
    provider_name: Optional[str] = None
    tag: Optional[str] = None
    quantization: Optional[str] = None
    max_completion_tokens: Optional[float] = None
    max_prompt_tokens: Optional[float] = None
    supported_parameters: Optional[List[str]] = None
    uptime_last_30m: Optional[float] = None
    supports_implicit_caching: Optional[bool] = None
    latency_last_30m: Optional[LatencyStats] = None
    throughput_last_30m: Optional[ThroughputStats] = None
    status: Optional[int] = None


class EndpointsArchitecture(BaseModel):
    tokenizer: str
    instruct_type: Optional[str] = None
    modality: str
    input_modalities: List[str]
    output_modalities: List[str]


class EndpointsData(BaseModel):
    id: str
    name: str
    created: float
    description: str
    architecture: EndpointsArchitecture
    endpoints: List[EndpointItem]


class EndpointsBlock(BaseModel):
    data: EndpointsData


# ---------------------------------------------------------------------------
# Activity data (from 3.1_activity_scrape.py)
# ---------------------------------------------------------------------------

class ActivityApp(BaseModel):
    id: Optional[int] = None
    created_at: Optional[str] = None
    description: Optional[str] = None
    title: Optional[str] = None
    main_url: Optional[str] = None
    origin_url: Optional[str] = None
    source_code_url: Optional[str] = None
    icon_class_name: Optional[str] = None
    favicon_url: Optional[str] = None
    categories: Optional[List[str]] = None


class ActivityTopApp(BaseModel):
    app_id: Optional[int] = None
    total_tokens: Optional[str] = None  # large integer as string
    total_requests: Optional[int] = None
    rank: Optional[int] = None
    app: Optional[ActivityApp] = None


class ActivityChartEntry(BaseModel):
    date: Optional[str] = None
    model_permaslug: Optional[str] = None
    variant: Optional[str] = None
    total_completion_tokens: Optional[int] = None
    total_prompt_tokens: Optional[int] = None
    total_native_tokens_reasoning: Optional[int] = None
    count: Optional[int] = None
    num_media_prompt: Optional[int] = None
    num_media_completion: Optional[int] = None
    num_audio_prompt: Optional[int] = None
    total_native_tokens_cached: Optional[int] = None
    total_tool_calls: Optional[int] = None
    requests_with_tool_call_errors: Optional[int] = None
    variant_permaslug: Optional[str] = None


class ActivityData(BaseModel):
    top_apps: Optional[List[ActivityTopApp]] = None
    top_apps_chart: Optional[List[ActivityChartEntry]] = None


class ActivityBlock(BaseModel):
    data: Optional[ActivityData] = None


# ---------------------------------------------------------------------------
# Provider data (from /api/frontend/all-providers)
# ---------------------------------------------------------------------------

class DataPolicy(BaseModel):
    training: Optional[bool] = None
    trainingOpenRouter: Optional[bool] = None
    retainsPrompts: Optional[bool] = None
    canPublish: Optional[bool] = None
    termsOfServiceURL: Optional[str] = None
    privacyPolicyURL: Optional[str] = None
    requiresUserIDs: Optional[bool] = None


class ProviderIcon(BaseModel):
    url: Optional[str] = None
    className: Optional[str] = None

    @model_validator(mode="after")
    def normalize_relative_icon_url(self) -> "ProviderIcon":
        """Normalize relative icon URLs to absolute OpenRouter URLs."""
        if not self.url:
            return self

        url = self.url.strip()
        if not url:
            return self

        # Keep already-absolute URLs unchanged.
        parsed = urlparse(url)
        if parsed.scheme in {"http", "https"} and parsed.netloc:
            normalized_url = url
        else:
            # Convert relative paths to absolute OpenRouter URLs.
            if url.startswith("/"):
                normalized_url = f"{OPENROUTER_BASE_URL}{url}"
            else:
                normalized_url = f"{OPENROUTER_BASE_URL}/{url}"

        self.url = f"{OPENROUTER_ICON_PROXY_PATH}?url={quote(normalized_url, safe='')}"
        return self


class ProviderItem(BaseModel):
    name: Optional[str] = None
    displayName: Optional[str] = None
    slug: Optional[str] = None
    baseUrl: Optional[str] = None
    dataPolicy: Optional[DataPolicy] = None
    headquarters: Optional[str] = None
    datacenters: Optional[List[str]] = None
    regionOverrides: Optional[Dict[str, Any]] = None
    hasChatCompletions: Optional[bool] = None
    hasCompletions: Optional[bool] = None
    isAbortable: Optional[bool] = None
    moderationRequired: Optional[bool] = None
    editors: Optional[List[Any]] = None
    owners: Optional[List[Any]] = None
    adapterName: Optional[str] = None
    statusPageUrl: Optional[str] = None
    byokEnabled: Optional[bool] = None
    icon: Optional[ProviderIcon] = None
    ignoredProviderModels: Optional[List[str]] = None
    sendClientIp: Optional[bool] = None
    pricingStrategy: Optional[str] = None


class ProvidersBlock(BaseModel):
    data: List[ProviderItem]


# ---------------------------------------------------------------------------
# Update top-level output to include providers
# ---------------------------------------------------------------------------

class AIModel(BaseModel):
    id: str
    base: BaseModelData
    benchmark: BenchmarkBlock
    endpoints: EndpointsBlock
    activity: Optional[ActivityBlock] = None
    providers: Optional[ProvidersBlock] = None
