from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.database import db
from app.database.sqlite_cache import build_ai_models_sqlite_cache
from app.routes.capability.services import router as capability_router
from app.routes.repositories.services import router as repositories_router
from config import ENV, MONGO_URL
from src.category.services import router as category_router
from src.octo_head.services import router as octo_head_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)

# Initialize Sentry for error tracking (commented out - install sentry-sdk if needed)
# import sentry_sdk
# if ENV != "local":
#     sentry_sdk.init(
#         dsn="https://your-sentry-dsn-here",
#         send_default_pii=True,
#     )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Application lifespan manager.
    Sets up database connection and ensures indexes.
    """
    # Setup Database
    db.setup({"MONGODB_URI": MONGO_URL})
    await db.ensure_indexes()
    build_ai_models_sqlite_cache()
    print(f"Application starting...")
    print(f"Environment: {ENV}")

    yield

    print("Application shutting down...")


app = FastAPI(
    title="AI Models API",
    description="API for managing and querying AI/LLM models with comprehensive filtering and sorting",
    version="1.0.0",
    lifespan=lifespan,
)

if ENV == "local":
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "null",
            "http://localhost",
            "http://127.0.0.1",
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:4173",
            "http://127.0.0.1:4173",
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:5500",
            "http://127.0.0.1:5500",
            "http://localhost:8000",
            "http://127.0.0.1:8000",
        ],
        allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["*"],
    )


@app.get("/", tags=["Health"])
async def root():
    """Health check endpoint"""
    return {
        "status": "healthy",
        "service": "AI Models API",
        "version": "1.0.0",
        "environment": ENV,
    }


# Include routers
app.include_router(repositories_router)
app.include_router(capability_router)
app.include_router(category_router)
app.include_router(octo_head_router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8000)
