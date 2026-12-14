# Enterprise RAG System - Architecture Documentation

## Overview

This is a production-ready Retrieval-Augmented Generation (RAG) system built with:
- **FastAPI** - High-performance async web framework
- **LangChain** - LLM orchestration and chaining
- **Qdrant** - Vector database for semantic search
- **Redis** - Caching layer for query responses
- **OpenAI** - Embeddings and LLM (GPT-4o)

---

## System Architecture

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         CLIENT REQUEST                                  │
└─────────────────────────────────┬───────────────────────────────────────┘
                                  │
                                  ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                        FASTAPI SERVER (port 8000)                       │
│  ┌─────────────────────────────────────────────────────────────────┐   │
│  │                     /query endpoint                              │   │
│  │  1. Validate input                                              │   │
│  │  2. Check Redis cache (exact query match)                       │   │
│  │  3. If cache miss → Execute RAG Chain                           │   │
│  │  4. Store result in Redis (TTL: 1 hour)                         │   │
│  │  5. Return response with sources                                │   │
│  └─────────────────────────────────────────────────────────────────┘   │
└─────────────────────────────────┬───────────────────────────────────────┘
                                  │
              ┌───────────────────┼───────────────────┐
              ▼                   ▼                   ▼
┌─────────────────────┐ ┌─────────────────┐ ┌─────────────────┐
│      REDIS          │ │     QDRANT      │ │     OPENAI      │
│   (Cache Layer)     │ │  (Vector Store) │ │   (LLM + Emb)   │
│                     │ │                 │ │                 │
│ Host: localhost     │ │ Host: localhost │ │ Model: gpt-4o   │
│ Port: 6379          │ │ Port: 6333      │ │ Emb: text-      │
│ TTL: 3600s          │ │ Collection:     │ │ embedding-3-    │
│                     │ │ rag_docs        │ │ small           │
└─────────────────────┘ └─────────────────┘ └─────────────────┘
```

---

## Component Details

### 1. Configuration (`src/config.py`)

Centralized settings management using environment variables with sensible defaults.

| Setting | Env Variable | Default | Description |
|---------|-------------|---------|-------------|
| OpenAI API Key | `OPENAI_API_KEY` | Required | Your OpenAI API key |
| Qdrant Host | `QDRANT_HOST` | `localhost` | Qdrant server hostname |
| Qdrant Port | `QDRANT_PORT` | `6333` | Qdrant gRPC/HTTP port |
| Redis Host | `REDIS_HOST` | `localhost` | Redis server hostname |
| Redis Port | `REDIS_PORT` | `6379` | Redis server port |
| Collection Name | `COLLECTION_NAME` | `rag_docs` | Qdrant collection name |

**Required**: `OPENAI_API_KEY` must be set in `.env` file.

---

### 2. Document Ingestion (`src/ingestion.py`)

Processes PDF documents and stores them in Qdrant.

**Flow:**
```
PDF File → PyPDFLoader → Text Splitter (500/50) → OpenAI Embeddings → Qdrant Vector Store
```

**Configuration:**
- Chunk size: 500 characters
- Chunk overlap: 50 characters
- Separators: `["\n\n", "\n", " ", ""]`
- Vector dimension: 1536 (text-embedding-3-small)
- Distance metric: COSINE

**Usage:**
```bash
python -m src.ingestion data/your_document.pdf
```

---

### 3. Retriever (`src/retriever.py`)

Provides similarity search over the vector store.

**Key Features:**
- Returns top-k similar documents (default: 5)
- Uses OpenAI embeddings for query encoding
- Configurable search parameters

---

### 4. QA Chain (`src/chain.py`)

Orchestrates the retrieval + generation pipeline.

**Chain Type**: `stuff` (stuffs all retrieved docs into context)

**Prompt Template:**
```
You are a helpful assistant. Use the following context to answer the question.
If the answer is not in the context, say 'I don't know'.

Context:
{context}

Question: {question}
Answer:
```

**Returns**: Answer + source documents with metadata

---

### 5. API Server (`src/main.py`)

FastAPI application with two endpoints:

#### POST `/query`
```json
// Request
{
  "query": "What is the leave policy?"
}

// Response (cache hit)
{
  "source": "cache",
  "result": {
    "answer": "...",
    "sources": [...]
  }
}

// Response (computed)
{
  "source": "computed",
  "result": {
    "answer": "...",
    "sources": [...]
  }
}
```

#### GET `/health`
```json
{
  "status": "healthy"
}
```

---

## Data Flow

```
┌─────────────┐     ┌──────────────┐     ┌─────────────┐     ┌────────────┐
│   Ingest    │────▶│  Qdrant      │────▶│  Retriever  │────▶│   Chain    │
│  (PDF)      │     │  (Vectors)   │     │  (Search)   │     │  (LLM)     │
└─────────────┘     └──────────────┘     └─────────────┘     └────────────┘
                                                                   │
                                                                   ▼
┌─────────────┐     ┌──────────────┐     ┌─────────────┐     ┌────────────┐
│   Client    │◀───│   FastAPI    │◀───│   Redis     │◀───│  Response  │
│  (Query)    │     │  (/query)    │     │  (Cache)    │     │  (Answer)  │
└─────────────┘     └──────────────┘     └─────────────┘     └────────────┘
```

---

## Deployment Requirements

### Local Development
1. **Qdrant**: `docker run -d -p 6333:6333 qdrant/qdrant`
2. **Redis**: `docker run -d -p 6379:6379 redis:7-alpine`
3. **OpenAI API Key**: Set in `.env` file

### Docker Compose (Recommended)
See `docker-compose.yml` for one-command setup.

### Production Considerations
- Use managed services (Qdrant Cloud, Redis Cloud, Azure OpenAI)
- Enable TLS for all connections
- Set up monitoring (Prometheus + Grafana)
- Configure rate limiting
- Use secrets management (Vault, AWS Secrets Manager)
- Horizontal scaling: Run multiple API replicas behind load balancer

---

## Environment Variables

Create a `.env` file from `.env.example`:

```env
# Required
OPENAI_API_KEY=sk-your-key-here

# Optional (defaults shown)
QDRANT_HOST=localhost
QDRANT_PORT=6333
REDIS_HOST=localhost
REDIS_PORT=6379
COLLECTION_NAME=rag_docs
```

---

## API Usage Examples

### cURL
```bash
# Query
curl -X POST http://localhost:8000/query \
  -H "Content-Type: application/json" \
  -d '{"query": "What is the leave policy?"}'

# Health check
curl http://localhost:8000/health
```

### Python Client
```python
import requests

response = requests.post(
    "http://localhost:8000/query",
    json={"query": "What is the leave policy?"}
)
print(response.json())
```

---

## Troubleshooting

| Issue | Solution |
|-------|----------|
| `Connection refused` to Qdrant | Ensure Qdrant is running on port 6333 |
| `Connection refused` to Redis | Ensure Redis is running on port 6379 |
| `Invalid API key` | Check `OPENAI_API_KEY` in `.env` |
| `Collection not found` | Run ingestion first: `python -m src.ingestion` |
| Empty results | Check PDF content, adjust chunk size |
| Slow responses | Enable Redis caching, check network latency |

---

## Extending the System

### Add New Document Types
Modify `ingestion.py` to use different loaders:
```python
from langchain_community.document_loaders import (
    TextLoader, CSVLoader, UnstructuredWordDocumentLoader
)
```

### Custom Prompt
Modify `chain.py` prompt template for domain-specific behavior.

### Hybrid Search
Extend `retriever.py` to combine vector + keyword search (BM25).

### Authentication
Add JWT/OAuth middleware to FastAPI for production use.

---

## License

MIT License - See LICENSE file for details.