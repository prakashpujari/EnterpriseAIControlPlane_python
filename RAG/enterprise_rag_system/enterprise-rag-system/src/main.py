"""FastAPI application for Enterprise RAG System."""
import json
import hashlib
import logging
from contextlib import asynccontextmanager
from typing import Optional

import redis
from fastapi import FastAPI, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from src.chain import get_qa_chain
from src.config import get_settings
from src.retriever import check_collection_exists

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)

_settings = get_settings()

# Global state
_qa_chain = None
_redis_client: Optional[redis.Redis] = None


def _get_redis_client() -> Optional[redis.Redis]:
    """Get or create Redis client with connection pooling."""
    global _redis_client
    if _redis_client is None:
        try:
            _redis_client = redis.Redis(
                host=_settings.REDIS_HOST,
                port=_settings.REDIS_PORT,
                decode_responses=True,
                socket_connect_timeout=5,
                socket_timeout=5,
                retry_on_timeout=True,
                health_check_interval=30,
            )
            # Test connection
            _redis_client.ping()
            logger.info("Connected to Redis at %s:%d", _settings.REDIS_HOST, _settings.REDIS_PORT)
        except Exception as e:
            logger.warning("Redis connection failed, caching disabled: %s", e)
            _redis_client = None
    return _redis_client


def _hash_query(query: str) -> str:
    """Create a stable hash for cache key."""
    return hashlib.sha256(query.encode()).hexdigest()[:32]


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager."""
    global _qa_chain

    # Startup
    logger.info("Starting Enterprise RAG API...")

    # Validate settings
    try:
        _settings.validate()
    except ValueError as e:
        logger.error("Configuration error: %s", e)
        raise

    # Check Qdrant collection
    if not check_collection_exists():
        logger.warning(
            "Qdrant collection '%s' not found. Run ingestion first: python -m src.ingestion",
            _settings.COLLECTION_NAME,
        )

    # Initialize QA chain. Don't abort startup if this fails (e.g. Qdrant
    # temporarily down): /health can still report status and /query
    # returns 503 until the chain is available.
    try:
        _qa_chain = get_qa_chain()
        logger.info("QA chain initialized successfully")
    except Exception as e:
        logger.error("Failed to initialize QA chain (API starting in degraded mode): %s", e)
        _qa_chain = None

    # Initialize Redis
    _get_redis_client()

    logger.info("API ready on http://0.0.0.0:8000")
    yield

    # Shutdown
    logger.info("Shutting down...")
    if _redis_client:
        try:
            _redis_client.close()
        except Exception:
            pass


app = FastAPI(
    title="Enterprise RAG API",
    version="1.0.0",
    description="Retrieval-Augmented Generation API with Qdrant and Redis caching",
    lifespan=lifespan,
)

# Allow the local React test UI (frontend/, Vite dev server) to call the API
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


class QueryRequest(BaseModel):
    """Query request model."""
    query: str = Field(..., min_length=1, max_length=2000, description="Question to ask")


class SourceInfo(BaseModel):
    """Source document information."""
    source: str
    page: int


class QueryResult(BaseModel):
    """Query result model."""
    answer: str
    sources: list[SourceInfo]


class QueryResponse(BaseModel):
    """Query response model."""
    source: str  # "cache" or "computed"
    result: QueryResult


@app.get("/health", tags=["Health"])
def health_check():
    """Health check endpoint."""
    redis_status = "connected" if _get_redis_client() else "disconnected"
    qdrant_status = "connected" if check_collection_exists() else "collection_missing"

    return {
        "status": "healthy",
        "services": {
            "redis": redis_status,
            "qdrant": qdrant_status,
        },
        "collection": _settings.COLLECTION_NAME,
    }


@app.post("/query", response_model=QueryResponse, tags=["RAG"])
async def query_rag(request: QueryRequest):
    """
    Query the RAG system.

    - Checks Redis cache first (exact query match via hash)
    - If cache miss, executes RAG chain
    - Stores result in Redis with TTL
    """
    global _qa_chain

    if _qa_chain is None:
        raise HTTPException(status_code=503, detail="QA chain not initialized")

    query_text = request.query.strip()
    if not query_text:
        raise HTTPException(status_code=400, detail="Query cannot be empty")

    # 1. Check Redis Cache
    redis_client = _get_redis_client()
    cache_key = f"rag:query:{_hash_query(query_text)}"

    if redis_client:
        try:
            cached = redis_client.get(cache_key)
            if cached:
                logger.info("Cache hit for query: %s...", query_text[:50])
                data = json.loads(cached)
                return QueryResponse(source="cache", result=QueryResult(**data))
        except Exception as e:
            logger.warning("Redis cache read failed: %s", e)

    # 2. Execute RAG Chain
    try:
        logger.info("Executing RAG chain for query: %s...", query_text[:50])
        response = _qa_chain.invoke_with_sources({"question": query_text})

        answer = response["result"]
        # Dedupe (source, page) pairs — several chunks can come from one page
        seen: set[tuple[str, int]] = set()
        sources = []
        for doc in response.get("source_documents", []):
            info = SourceInfo(
                source=doc.metadata.get("source", "unknown"),
                page=doc.metadata.get("page", doc.metadata.get("page_number", 0)),
            )
            key = (info.source, info.page)
            if key not in seen:
                seen.add(key)
                sources.append(info)

        result = QueryResult(answer=answer, sources=sources)

        # 3. Save to Redis Cache
        if redis_client:
            try:
                redis_client.setex(cache_key, _settings.CACHE_TTL, result.model_dump_json())
                logger.debug("Cached result for query hash: %s", cache_key)
            except Exception as e:
                logger.warning("Redis cache write failed: %s", e)

        return QueryResponse(source="computed", result=result)

    except Exception as e:
        logger.error("RAG chain execution failed: %s", e)
        raise HTTPException(status_code=500, detail=f"Query processing failed: {str(e)}")


# For backward compatibility - direct chain access
def get_chain():
    """Get the QA chain instance (for testing)."""
    return _qa_chain