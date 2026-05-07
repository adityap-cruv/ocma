# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

This is an **AI/LLM Models API** built with FastAPI. The system provides:
- Comprehensive AI model database with benchmarks and performance metrics
- Advanced filtering and sorting capabilities for model discovery
- Statistical analysis of model performance across various metrics
- Model metadata including pricing, context length, providers, and activity data

## Development Commands

### Running the Application

Start the development server:
```bash
python main.py
# Or with uvicorn directly:
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

For production deployment:
```bash
gunicorn main:app -w 4 -k uvicorn.workers.UvicornWorker --bind 0.0.0.0:8000
```

### Testing

Run tests:
```bash
pytest
# Run with async support:
pytest -v --asyncio-mode=auto
```

### Dependencies

Install dependencies:
```bash
pip install -r requirements.txt
```

### Accessing API Documentation

Once the server is running:
- Swagger UI: http://localhost:8000/docs
- ReDoc: http://localhost:8000/redoc

## Architecture

### Database Schema

The application uses MongoDB with a primary collection `llm_models` (accessed via `db.llm_models`). Each document follows the `AIModel` schema defined in `src/repositories/llms/models.py`:

**AIModel Structure:**
```
{
  "id": str,                    # Canonical model identifier
  "base": BaseModelData {       # Core model information
    "id": str,
    "canonical_slug": str,
    "name": str,
    "created": float,           # Unix timestamp
    "pricing": {
      "prompt": str,
      "completion": str,
      ...
    },
    "context_length": float,
    "architecture": {
      "modality": str,
      "input_modalities": [str],
      "output_modalities": [str],
      ...
    },
    "description": str,
    ...
  },
  "benchmark": BenchmarkBlock {  # Performance benchmarks
    "data": [{
      "percentiles": {
        "intelligence_percentile": int,
        "coding_percentile": int,
        "agentic_percentile": int
      },
      "evaluations": { ... }
    }]
  },
  "endpoints": EndpointsBlock {  # Available API endpoints
    "data": {
      "endpoints": [EndpointItem],
      ...
    }
  },
  "activity": ActivityBlock {    # Usage statistics
    "data": {
      "top_apps_chart": [{
        "count": int,            # Usage count
        ...
      }]
    }
  },
  "providers": ProvidersBlock {  # Provider information
    "data": [ProviderItem]
  }
}
```

### Module Structure

**app/** - Application layer
- `app/database/`: MongoDB abstraction layer
  - `abc.py`: `AbstractMongoEntityManager` - base class for MongoDB operations
  - `services.py`: `MongoDB` class - connects to `llm_models` collection
  - `models.py`: `MetaBaseModel` - base Pydantic model with metadata fields
  - `utils.py`: Utility functions (nanoid generation, etc.)
- `app/models.py`: API request/response models and enums
  - `ListModelsResponse`, `ModelDetailResponse`, `ErrorResponse`
  - `ModelSortBy`, `SortOrder`, `ModalityFilter` enums

**src/** - Domain layer
- `src/repositories/llms/models.py`: Complete AI model schema definitions
  - `AIModel`, `BaseModelData`, `BenchmarkBlock`, `EndpointsBlock`, `ActivityBlock`, `ProvidersBlock`
  - All nested models for benchmarks, pricing, architecture, etc.
- `src/capability/`: Capability models (for future marketplace features)
- `src/contribution/`: Contribution models (for future marketplace features)
- `src/category/`: Category models (for future marketplace features)

**main.py** - FastAPI application with AI model endpoints

### Configuration

Key environment variables (see `config.py`):

**Required**:
- `MONGO_URL`: MongoDB connection string
- `DB_NAME`: Database name (default: "cms_db")

**Optional**:
- `ENV`: Environment name ("local", "staging", "production")

## API Endpoints

### Health Check
- `GET /` - Health check and service information

### Model Listing
- `GET /models` - List AI models with comprehensive filtering and sorting

**Query Parameters:**

*Pagination:*
- `limit` (1-100, default 50): Number of models to return
- `offset` (default 0): Number of models to skip

*Sorting:*
- `sort_by`: Field to sort by
  - `intelligence_percentile` (default)
  - `coding_percentile`
  - `agentic_percentile`
  - `activity_count`
  - `created_date`
  - `context_length`
  - `prompt_price`
  - `completion_price`
- `sort_order`: `asc` or `desc` (default: `desc`)

*Filtering:*
- `search`: Search in name, description, or canonical_slug (case-insensitive)
- `modality`: Filter by modality type (`text`, `multimodal`, `image`, `audio`)
- `min_context_length`, `max_context_length`: Context length range
- `min_intelligence_percentile`, `max_intelligence_percentile`: Intelligence score range (0-100)
- `min_coding_percentile`, `max_coding_percentile`: Coding score range (0-100)
- `min_agentic_percentile`, `max_agentic_percentile`: Agentic capability range (0-100)
- `provider_name`: Filter by provider name (partial match, case-insensitive)
- `min_activity_count`, `max_activity_count`: Usage/activity count range
- `min_prompt_price`, `max_prompt_price`: Prompt token price range
- `min_completion_price`, `max_completion_price`: Completion token price range
- `has_benchmarks`: Filter models with/without benchmark data (boolean)
- `has_activity`: Filter models with/without activity data (boolean)

**Example Requests:**
```bash
# Get top 10 most intelligent models
GET /models?limit=10&sort_by=intelligence_percentile&sort_order=desc

# Find multimodal models with high coding scores
GET /models?modality=multimodal&min_coding_percentile=80

# Search for GPT models with large context
GET /models?search=gpt&min_context_length=100000

# Find budget-friendly models
GET /models?max_prompt_price=0.0001&max_completion_price=0.0005
```

### Model Details
- `GET /models/{model_id}` - Get detailed information for a specific model
  - Looks up by `id` field first, then falls back to MongoDB `_id`

### Statistics
- `GET /models/stats/summary` - Get aggregate statistics
  - Total model count
  - Average context length, min/max
  - Average percentile scores
  - Breakdown by modality

- `GET /models/stats/top-performers` - Get top performing models by metric
  - Query params: `limit` (1-50, default 10), `metric` (ModelSortBy enum)

## Important Patterns

### Async/Await Throughout
All database operations use async/await:
- MongoDB queries use Motor (PyMongo async driver)
- FastAPI endpoints are all async functions
- Proper async context managers for database cursors

### Query Building Pattern
The `build_filter_query()` function in main.py constructs MongoDB queries from query parameters:
- Handles range filters (min/max) by building `$gte`/`$lte` operators
- Supports text search with `$regex` and case-insensitive matching
- Handles existence checks with `$exists` and `$ne` operators
- Combines multiple filters in a single query dict

**Example:**
```python
# User provides: min_intelligence_percentile=80
# Generated query:
{
  "benchmark.data.0.percentiles.intelligence_percentile": {
    "$gte": 80
  }
}
```

### Nested Field Queries
MongoDB queries use dot notation to access nested fields:
- `base.name` - Model name
- `base.pricing.prompt` - Prompt token price
- `benchmark.data.0.percentiles.intelligence_percentile` - Intelligence score
- `activity.data.top_apps_chart.0.count` - Activity count

### Response Serialization
MongoDB `_id` (ObjectId) is converted to string for JSON serialization:
```python
if "_id" in model:
    model["_id"] = str(model["_id"])
```

### Error Handling
- All endpoints wrap operations in try/except
- Exceptions are captured by Sentry (when enabled)
- HTTP exceptions are raised with appropriate status codes
- Generic errors return 500 with error message

## Data Model Notes

### Pricing Storage
Prices are stored as **strings** in the database (not floats):
- `base.pricing.prompt`: String representation of price per token
- `base.pricing.completion`: String representation of price per token
- When filtering by price, convert float to string for MongoDB query

### Benchmark Percentiles
Percentiles are stored in the first item of the `benchmark.data` array:
- Access via: `benchmark.data.0.percentiles.intelligence_percentile`
- Range: 0-100 (integer)
- Not all models have benchmark data (use `has_benchmarks` filter)

### Activity Count
Activity metrics are in the first item of `activity.data.top_apps_chart`:
- Access via: `activity.data.top_apps_chart.0.count`
- Represents usage/popularity
- Not all models have activity data (use `has_activity` filter)

### Modality Types
Common modality values:
- `text`: Text-only models
- `multimodal`: Models supporting multiple input/output types
- `image`: Image-focused models
- `audio`: Audio-focused models

## Testing Considerations

When writing tests:
- Mock MongoDB connection and queries
- Test query building logic with various filter combinations
- Verify pagination (limit, offset)
- Test sorting (ascending/descending, different fields)
- Test edge cases (empty results, missing fields, invalid IDs)
- Use `httpx.AsyncClient` for API endpoint testing

**Example test structure:**
```python
import pytest
from httpx import AsyncClient
from main import app

@pytest.mark.asyncio
async def test_list_models():
    async with AsyncClient(app=app, base_url="http://test") as client:
        response = await client.get("/models?limit=10")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "success"
        assert len(data["models"]) <= 10
```

## Common Workflows

### Finding Top Models by Performance
1. Use `/models?sort_by=intelligence_percentile&sort_order=desc&limit=10`
2. Add filters like `min_context_length` for specific requirements
3. Use `has_benchmarks=true` to ensure valid data

### Budget-Optimized Search
1. Set `max_prompt_price` and `max_completion_price`
2. Sort by `context_length` descending to maximize value
3. Filter by required modality

### Provider Comparison
1. Filter by `provider_name` (e.g., "openai", "anthropic")
2. Sort by `activity_count` to see most popular
3. Compare `benchmark.data.0.percentiles` for quality

### Statistical Analysis
1. Use `/models/stats/summary` for overview
2. Use `/models/stats/top-performers?metric=coding_percentile` for rankings
3. Combine with filtering for subset analysis

## Future Extensions

The codebase includes placeholder models for future marketplace features:
- `src/capability/`: Capability definitions and marketplace
- `src/contribution/`: User/community contributions
- `src/category/`: Capability categorization
- These are currently defined but not integrated into main.py

## Known Issues

- Pricing comparison may have inconsistencies due to string storage format
- Activity count only looks at first chart entry (`top_apps_chart.0`)
- Some models may have incomplete benchmark or activity data
- No authentication/authorization currently implemented
