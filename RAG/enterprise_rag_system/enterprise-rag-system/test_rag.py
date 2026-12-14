#!/usr/bin/env python
"""End-to-end test script for Enterprise RAG System."""
import os
import sys
import asyncio
import httpx
from pathlib import Path

# Windows consoles default to cp1252, which can't encode the emoji below
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# Add src to path
sys.path.insert(0, str(Path(__file__).parent / "src"))

from src.config import get_settings
from src.retriever import check_collection_exists, get_collection_info
from src.chain import get_qa_chain


def test_config():
    """Test configuration loading."""
    print("🔧 Testing configuration...")
    settings = get_settings()

    # Check required (validate() also rejects the placeholder values
    # from .env.example; get_settings() already ran it at import time)
    try:
        settings.validate()
    except ValueError as e:
        print(f"  ❌ {e}")
        return False

    print(f"  ✓ OpenAI API Key: {'*' * 8}...{settings.OPENAI_API_KEY[-4:]}")
    print(f"  ✓ Qdrant: {settings.QDRANT_HOST}:{settings.QDRANT_PORT}")
    print(f"  ✓ Redis: {settings.REDIS_HOST}:{settings.REDIS_PORT}")
    print(f"  ✓ Collection: {settings.COLLECTION_NAME}")
    print(f"  ✓ Embedding: {settings.EMBEDDING_MODEL} ({settings.EMBEDDING_DIM}d)")
    print(f"  ✓ LLM: {settings.LLM_MODEL}")
    return True


def test_qdrant_connection():
    """Test Qdrant connectivity."""
    print("\n🔍 Testing Qdrant connection...")
    try:
        # check_collection_exists() swallows connection errors, so probe
        # the connection explicitly to distinguish "down" from "no collection"
        from src.retriever import get_qdrant_client
        get_qdrant_client().get_collections()
        exists = check_collection_exists()
        if exists:
            info = get_collection_info()
            print(f"  ✓ Connected to Qdrant")
            print(f"  ✓ Collection '{info.config.params.vectors.size}d' exists with {info.points_count} points")
        else:
            print(f"  ⚠ Connected to Qdrant but collection '{get_settings().COLLECTION_NAME}' not found")
            print(f"     Run ingestion first: python -m src.ingestion data/sample_policy.txt")
        return True
    except Exception as e:
        print(f"  ❌ Qdrant connection failed: {e}")
        print(f"     Make sure Qdrant is running: docker run -d -p 6333:6333 qdrant/qdrant")
        return False


def test_redis_connection():
    """Test Redis connectivity."""
    print("\n🔍 Testing Redis connection...")
    try:
        import redis
        settings = get_settings()
        client = redis.Redis(
            host=settings.REDIS_HOST,
            port=settings.REDIS_PORT,
            decode_responses=True,
            socket_connect_timeout=5,
        )
        client.ping()
        print(f"  ✓ Connected to Redis at {settings.REDIS_HOST}:{settings.REDIS_PORT}")
        return True
    except Exception as e:
        print(f"  ⚠ Redis connection failed (caching disabled): {e}")
        print(f"     Make sure Redis is running: docker run -d -p 6379:6379 redis:7-alpine")
        return True  # Not critical


def test_chain_initialization():
    """Test QA chain initialization."""
    print("\n🔗 Testing QA chain initialization...")
    try:
        chain = get_qa_chain()
        print(f"  ✓ Chain initialized with retriever")
        return True
    except Exception as e:
        print(f"  ❌ Chain initialization failed: {e}")
        return False


def test_query(question: str = "What is this document about?"):
    """Test a sample query."""
    print(f"\n❓ Testing query: '{question}'")
    try:
        chain = get_qa_chain()
        response = chain.invoke_with_sources({"question": question})
        answer = response["result"]
        sources = response.get("source_documents", [])

        print(f"  ✓ Answer: {answer[:200]}...")
        print(f"  ✓ Sources: {len(sources)} documents retrieved")
        for i, doc in enumerate(sources[:3], 1):
            src = doc.metadata.get("source", "unknown")
            page = doc.metadata.get("page", doc.metadata.get("page_number", "N/A"))
            print(f"     [{i}] {src} (page {page})")
        return True
    except Exception as e:
        print(f"  ❌ Query failed: {e}")
        return False


async def test_api():
    """Test API endpoints."""
    print("\n🌐 Testing API endpoints...")
    base_url = "http://localhost:8000"

    async with httpx.AsyncClient(timeout=30.0) as client:
        # Health check
        try:
            resp = await client.get(f"{base_url}/health")
            if resp.status_code == 200:
                data = resp.json()
                print(f"  ✓ Health check: {data['status']}")
                print(f"    Services: {data['services']}")
            else:
                print(f"  ❌ Health check failed: {resp.status_code}")
                return False
        except Exception as e:
            print(f"  ❌ API not reachable: {e}")
            print(f"     Start server: uvicorn src.main:app --reload --port 8000")
            return False

        # Query endpoint
        try:
            resp = await client.post(
                f"{base_url}/query",
                json={"query": "What is the main topic of the document?"},
            )
            if resp.status_code == 200:
                data = resp.json()
                print(f"  ✓ Query endpoint works (source: {data['source']})")
                print(f"    Answer: {data['result']['answer'][:100]}...")
            else:
                print(f"  ❌ Query failed: {resp.status_code} - {resp.text}")
                return False
        except Exception as e:
            print(f"  ❌ Query request failed: {e}")
            return False

    return True


def main():
    """Run all tests."""
    print("=" * 60)
    print("Enterprise RAG System - End-to-End Test")
    print("=" * 60)

    # Load .env
    from dotenv import load_dotenv
    load_dotenv()

    results = []

    # Run tests
    results.append(("Configuration", test_config()))
    results.append(("Qdrant Connection", test_qdrant_connection()))
    results.append(("Redis Connection", test_redis_connection()))
    results.append(("Chain Initialization", test_chain_initialization()))

    # Only test query if collection exists
    if check_collection_exists():
        results.append(("Sample Query", test_query()))
    else:
        print("\n❓ Skipping query test (no collection found)")

    # Summary
    print("\n" + "=" * 60)
    print("TEST SUMMARY")
    print("=" * 60)
    for name, passed in results:
        status = "✓ PASS" if passed else "❌ FAIL"
        print(f"  {status}: {name}")

    all_passed = all(passed for _, passed in results)
    print("=" * 60)

    if all_passed:
        print("🎉 All tests passed!")
        return 0
    else:
        print("⚠ Some tests failed. Check output above.")
        return 1


if __name__ == "__main__":
    sys.exit(main())