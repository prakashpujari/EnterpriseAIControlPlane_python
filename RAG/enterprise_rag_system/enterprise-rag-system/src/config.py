import os
from dotenv import load_dotenv, dotenv_values
from functools import lru_cache

load_dotenv()

# Non-secret provider/model choices in .env win over stale values in the
# process environment (e.g. an old GROQ_MODEL env var pointing at a
# retired model). Secrets are NOT in this list: API keys (OPENAI_API_KEY,
# GROQ_API_KEY, QDRANT_API_KEY) are taken from the environment when set,
# otherwise from .env via load_dotenv() above.
for _key in (
    "LLM_PROVIDER",
    "GROQ_MODEL",
    "EMBEDDING_PROVIDER",
    "LOCAL_EMBEDDING_MODEL",
    "EMBEDDING_DIM",
    "QDRANT_PATH",
    "QDRANT_URL",
):
    _val = dotenv_values().get(_key)
    if _val:
        os.environ[_key] = _val


class Settings:
    """Application settings with validation."""

    # Required
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")

    # Optional with defaults
    QDRANT_HOST: str = os.getenv("QDRANT_HOST", "localhost")
    QDRANT_PORT: int = int(os.getenv("QDRANT_PORT", "6333"))
    # If set (e.g. "./qdrant_data" or ":memory:"), use Qdrant's embedded
    # local mode instead of a server — handy for local dev without Docker.
    QDRANT_PATH: str = os.getenv("QDRANT_PATH", "")

    # Qdrant Cloud API (optional). Sample placeholder values live in
    # .env.example / .env; placeholders such as
    # "https://your-cluster.qdrant.io:6333" or "your_qdrant_api_key_here"
    # are treated as unset (see src/retriever.py).
    QDRANT_URL: str = os.getenv("QDRANT_URL", "")
    QDRANT_API_KEY: str = os.getenv("QDRANT_API_KEY", "")
    REDIS_HOST: str = os.getenv("REDIS_HOST", "localhost")
    REDIS_PORT: int = int(os.getenv("REDIS_PORT", "6379"))
    COLLECTION_NAME: str = os.getenv("COLLECTION_NAME", "rag_docs")

    # Ingestion settings
    CHUNK_SIZE: int = int(os.getenv("CHUNK_SIZE", "500"))
    CHUNK_OVERLAP: int = int(os.getenv("CHUNK_OVERLAP", "50"))
    # "openai" (default) or "local" (HuggingFace sentence-transformers,
    # no API key / network needed after first model download)
    EMBEDDING_PROVIDER: str = os.getenv("EMBEDDING_PROVIDER", "openai")
    EMBEDDING_MODEL: str = os.getenv("EMBEDDING_MODEL", "text-embedding-3-small")
    LOCAL_EMBEDDING_MODEL: str = os.getenv(
        "LOCAL_EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2"
    )
    EMBEDDING_DIM: int = int(os.getenv("EMBEDDING_DIM", "1536"))

    # LLM settings: LLM_PROVIDER is "openai" (default) or "groq".
    # Groq (https://console.groq.com/keys) serves chat models only —
    # it has no embeddings API, so embeddings stay OpenAI or local.
    LLM_PROVIDER: str = os.getenv("LLM_PROVIDER", "openai")
    LLM_MODEL: str = os.getenv("LLM_MODEL", "gpt-4o")
    GROQ_API_KEY: str = os.getenv("GROQ_API_KEY", "")
    GROQ_MODEL: str = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")
    LLM_TEMPERATURE: float = float(os.getenv("LLM_TEMPERATURE", "0"))

    # Cache settings
    CACHE_TTL: int = int(os.getenv("CACHE_TTL", "3600"))

    # Retrieval settings
    TOP_K: int = int(os.getenv("TOP_K", "5"))

    # Placeholder values shipped in .env.example — treated as "not set".
    _PLACEHOLDER_KEYS = {
        "your-api-key-here",
        "your_openai_api_key_here",
        "your_groq_api_key_here",
    }

    def validate(self) -> None:
        """Validate required settings for the configured providers."""
        provider = (self.LLM_PROVIDER or "openai").strip().lower()
        embedding_provider = (self.EMBEDDING_PROVIDER or "openai").strip().lower()

        if provider == "groq":
            groq_key = (self.GROQ_API_KEY or "").strip()
            if not groq_key or groq_key in self._PLACEHOLDER_KEYS:
                raise ValueError(
                    "GROQ_API_KEY is required when LLM_PROVIDER=groq. "
                    "Set it in .env file or environment."
                )

        # OpenAI key is needed for the OpenAI LLM and/or OpenAI embeddings
        if provider != "groq" or embedding_provider != "local":
            key = (self.OPENAI_API_KEY or "").strip()
            if not key or key in self._PLACEHOLDER_KEYS:
                raise ValueError(
                    "OPENAI_API_KEY is required. Set it in .env file or environment."
                )

    def __init__(self):
        self.validate()


@lru_cache()
def get_settings() -> Settings:
    """Cached settings instance."""
    return Settings()


# Backward compatibility
settings = get_settings()