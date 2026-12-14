"""Retriever module for vector similarity search."""
from langchain_openai import OpenAIEmbeddings
from langchain_qdrant import QdrantVectorStore
from qdrant_client import QdrantClient
from qdrant_client.http.exceptions import UnexpectedResponse
from src.config import get_settings
import logging

logger = logging.getLogger(__name__)

_settings = get_settings()

# Singleton clients for connection reuse
_embeddings = None
_qdrant_client = None
_vector_store = None


def get_embeddings():
    """Get or create the embeddings instance (singleton).

    EMBEDDING_PROVIDER=local uses a HuggingFace sentence-transformers
    model on this machine (no API key needed); anything else uses
    OpenAI embeddings. Note the vector dimension must match the model:
    text-embedding-3-small = 1536, all-MiniLM-L6-v2 = 384 — set
    EMBEDDING_DIM accordingly and re-ingest into a recreated collection.
    """
    global _embeddings
    if _embeddings is None:
        if (_settings.EMBEDDING_PROVIDER or "").strip().lower() == "local":
            from langchain_huggingface import HuggingFaceEmbeddings

            # low_cpu_mem_usage avoids memory-mapping the safetensors
            # weights, which fails on Windows with large models
            # ("paging file is too small", os error 1455) — e.g.
            # nvidia/Nemotron-3.5-Embed-1B-BF16 (2048d).
            _embeddings = HuggingFaceEmbeddings(
                model_name=_settings.LOCAL_EMBEDDING_MODEL,
                model_kwargs={"model_kwargs": {"low_cpu_mem_usage": True}},
            )
            logger.info("Using local embeddings: %s", _settings.LOCAL_EMBEDDING_MODEL)
        else:
            _embeddings = OpenAIEmbeddings(
                model=_settings.EMBEDDING_MODEL,
                openai_api_key=_settings.OPENAI_API_KEY,
            )
    return _embeddings


# Backwards-compatible private alias
_get_embeddings = get_embeddings


# Sample placeholder values shipped in .env.example / .env — treated as unset
_QDRANT_PLACEHOLDERS = {"", "your_qdrant_api_key_here", "your-api-key-here"}


def _is_placeholder(value: str) -> bool:
    v = (value or "").strip()
    return v in _QDRANT_PLACEHOLDERS or "your-" in v or "<" in v or ">" in v


def _qdrant_cloud_url() -> str:
    """Return the configured Qdrant Cloud URL, or "" if unset/placeholder."""
    url = (_settings.QDRANT_URL or "").strip()
    return "" if _is_placeholder(url) else url


def get_qdrant_client() -> QdrantClient:
    """Get or create Qdrant client (singleton).

    Precedence: embedded local mode (QDRANT_PATH, e.g. "./qdrant_data" or
    ":memory:") > Qdrant Cloud (QDRANT_URL + QDRANT_API_KEY) > server at
    QDRANT_HOST:QDRANT_PORT. Placeholder sample values for the cloud URL/key
    are ignored. Only caches the client once the connection has succeeded,
    so a failed attempt is retried on the next call.
    """
    global _qdrant_client
    if _qdrant_client is None:
        try:
            if _settings.QDRANT_PATH:
                client = QdrantClient(path=_settings.QDRANT_PATH)
                logger.info("Using local Qdrant at path %s", _settings.QDRANT_PATH)
            elif _qdrant_cloud_url():
                api_key = _settings.QDRANT_API_KEY
                client = QdrantClient(
                    url=_qdrant_cloud_url(),
                    api_key=None if _is_placeholder(api_key) else api_key,
                    timeout=30,
                )
                client.get_collections()
                logger.info("Connected to Qdrant Cloud at %s", _qdrant_cloud_url())
            else:
                client = QdrantClient(
                    host=_settings.QDRANT_HOST,
                    port=_settings.QDRANT_PORT,
                    timeout=30,
                )
                # Test connection
                client.get_collections()
                logger.info("Connected to Qdrant at %s:%d", _settings.QDRANT_HOST, _settings.QDRANT_PORT)
            _qdrant_client = client
        except Exception as e:
            logger.error("Failed to connect to Qdrant: %s", e)
            raise
    return _qdrant_client


# Backwards-compatible private alias
_get_qdrant_client = get_qdrant_client


def _get_vector_store() -> QdrantVectorStore:
    """Get or create vector store (singleton)."""
    global _vector_store
    if _vector_store is None:
        _vector_store = QdrantVectorStore(
            client=_get_qdrant_client(),
            collection_name=_settings.COLLECTION_NAME,
            embedding=_get_embeddings(),
        )
    return _vector_store


def get_retriever(top_k: int | None = None):
    """
    Get a retriever for similarity search.

    Args:
        top_k: Number of documents to retrieve. Defaults to settings.TOP_K.

    Returns:
        Configured retriever instance.
    """
    k = top_k or _settings.TOP_K
    vector_store = _get_vector_store()
    return vector_store.as_retriever(search_kwargs={"k": k})


def check_collection_exists() -> bool:
    """Check if the collection exists in Qdrant."""
    try:
        client = _get_qdrant_client()
        collections = client.get_collections().collections
        return any(c.name == _settings.COLLECTION_NAME for c in collections)
    except UnexpectedResponse:
        return False
    except Exception as e:
        logger.error("Error checking collection: %s", e)
        return False


def get_collection_info():
    """Get collection info if it exists."""
    try:
        client = _get_qdrant_client()
        return client.get_collection(_settings.COLLECTION_NAME)
    except Exception:
        return None