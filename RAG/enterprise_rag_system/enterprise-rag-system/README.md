# Enterprise RAG System

A production-ready Retrieval-Augmented Generation (RAG) system built with **FastAPI**, **LangChain**, **Qdrant**, **Redis**, and **OpenAI**.

## 🏗️ Architecture

```
┌─────────────┐     ┌──────────────┐     ┌─────────────┐     ┌────────────┐
│   Ingest    │────▶│   Qdrant     │────▶│  Retriever  │────▶│   Chain    │
│  (PDF)      │     │  (Vectors)   │     │  (Search)   │     │  (LLM)     │
└─────────────┘     └──────────────┘     └─────────────┘     └────────────┘
                                                                   │
                                                                   ▼
┌─────────────┐     ┌──────────────┐     ┌─────────────┐     ┌────────────┐
│   Client    │◀───│   FastAPI    │◀───│   Redis     │◀───│  Response  │
│  (Query)    │     │  (/query)    │     │  (Cache)    │     │  (Answer)  │
└─────────────┘     └──────────────┘     └─────────────┘     └────────────┘
```

**Key Components:**
- **FastAPI** - High-performance async API with automatic OpenAPI docs
- **LangChain** - LLM orchestration using modern LCEL (LangChain Expression Language)
- **Qdrant** - Vector database for semantic similarity search
- **Redis** - Query response caching (1-hour TTL)
- **OpenAI** - GPT-4o for generation, text-embedding-3-small for embeddings

## 📁 Project Structure

```
enterprise-rag-system/
│
├── data/                           # Input documents for ingestion
│   └── README_data.txt             # Place your PDFs here
│
├── src/                            # Source code package
│   ├── __init__.py
│   ├── config.py                   # Configuration & environment management
│   ├── ingestion.py                # Document loading, chunking, indexing
│   ├── retriever.py                # Vector similarity search
│   ├── chain.py                    # RAG chain with LCEL
│   └── main.py                     # FastAPI application
│
├── .env.example                    # Environment variables template
├── .env                            # Local configuration (create from example)
├── .dockerignore
├── Dockerfile                      # Multi-stage production container
├── docker-compose.yml              # Full stack: Qdrant + Redis + API
├── Makefile                        # Common development commands
├── requirements.txt                # Python dependencies
├── test_rag.py                     # End-to-end test script
├── ARCHITECTURE.md                 # Detailed architecture documentation
└── README.md                       # This file
```

## 🚀 Quick Start

### Option 1: Docker Compose (Recommended)

```bash
# 1. Clone and navigate
cd enterprise-rag-system

# 2. Configure environment
cp .env.example .env
# Edit .env and add your OPENAI_API_KEY

# 3. Start all services
make docker-up
# OR: docker-compose up -d

# 4. Ingest documents (place PDFs in data/ first)
make run-ingestion PDF=data/your_document.pdf

# 5. API is ready at http://localhost:8000
#    - Interactive docs: http://localhost:8000/docs
#    - Health check: http://localhost:8000/health
```

### Option 2: Local Development

```bash
# 1. Create virtual environment
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate

# 2. Install dependencies
make install
# OR: pip install -r requirements.txt

# 3. Start Qdrant & Redis (via Docker)
docker run -d -p 6333:6333 qdrant/qdrant
docker run -d -p 6379:6379 redis:7-alpine

#    ...or skip the Qdrant server entirely with embedded local mode:
#    set QDRANT_PATH=./qdrant_data in .env (data persists in ./qdrant_data/),
#    then ingest and run the API as below. Redis is still needed for caching
#    (the API degrades gracefully to no-cache if Redis is down).

# 4. Configure environment
cp .env.example .env
# Edit .env with your OPENAI_API_KEY

# 5. Ingest documents
make run-ingestion PDF=data/your_document.pdf

# 6. Start API server
make run-api
# OR: uvicorn src.main:app --reload --port 8000
```

## 📖 API Usage

### Query Endpoint

```bash
curl -X POST http://localhost:8000/query \
  -H "Content-Type: application/json" \
  -d '{"query": "What is the leave policy?"}'
```

**Response:**
```json
{
  "source": "computed",
  "result": {
    "answer": "Based on the document, the leave policy states...",
    "sources": [
      {"source": "data/policy.pdf", "page": 3},
      {"source": "data/policy.pdf", "page": 4}
    ]
  }
}
```

### Health Check

```bash
curl http://localhost:8000/health
```

**Response:**
```json
{
  "status": "healthy",
  "services": {
    "redis": "connected",
    "qdrant": "connected"
  },
  "collection": "rag_docs"
}
```

### Python Client

```python
import requests

response = requests.post(
    "http://localhost:8000/query",
    json={"query": "What is the leave policy?"}
)
data = response.json()
print(data["result"]["answer"])
```

## ⚙️ Configuration

All settings via environment variables (`.env` file):

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `OPENAI_API_KEY` | ✅ | - | OpenAI API key |
| `QDRANT_HOST` | | `localhost` | Qdrant hostname |
| `QDRANT_PORT` | | `6333` | Qdrant port |
| `QDRANT_PATH` | | *(empty)* | Embedded local Qdrant path, e.g. `./qdrant_data` or `:memory:` (takes precedence over URL/host) |
| `QDRANT_URL` | | *(placeholder)* | Qdrant Cloud URL, e.g. `https://your-cluster.qdrant.io:6333` — sample placeholder in `.env` is ignored until replaced |
| `QDRANT_API_KEY` | | *(placeholder)* | Qdrant Cloud API key — sample placeholder `your_qdrant_api_key_here` is ignored until replaced |
| `REDIS_HOST` | | `localhost` | Redis hostname |
| `REDIS_PORT` | | `6379` | Redis port |
| `COLLECTION_NAME` | | `rag_docs` | Qdrant collection |
| `EMBEDDING_MODEL` | | `text-embedding-3-small` | Embedding model |
| `EMBEDDING_DIM` | | `1536` | Embedding dimensions |
| `LLM_MODEL` | | `gpt-4o` | Generation model |
| `LLM_TEMPERATURE` | | `0` | Sampling temperature |
| `CHUNK_SIZE` | | `500` | Text chunk size |
| `CHUNK_OVERLAP` | | `50` | Chunk overlap |
| `TOP_K` | | `5` | Documents to retrieve |
| `CACHE_TTL` | | `3600` | Cache TTL (seconds) |

## 🧪 Testing

```bash
# Run end-to-end tests
make test
# OR: python test_rag.py
```

Tests verify:
- Configuration loading
- Qdrant connectivity
- Redis connectivity
- Chain initialization
- Sample query execution
- API endpoints (if server running)

## 🐳 Docker Deployment

### Production Build

```bash
# Build image
make docker-build

# Run with docker-compose (includes Qdrant, Redis, API)
make docker-up
```

### Docker Compose Services

| Service | Port | Health Check |
|---------|------|--------------|
| `qdrant` | 6333 | `/health` |
| `redis` | 6379 | `PING` |
| `api` | 8000 | `/health` |

### Environment for Docker

```bash
# .env file for docker-compose
OPENAI_API_KEY=your_key_here
# Other vars use docker-compose.yml defaults (service names)
```

## 🔧 Development Commands

```bash
# Install dependencies
make install

# Start API with auto-reload
make run-api

# Ingest documents (recreate collection)
make run-ingestion PDF=data/file.pdf

# Run tests
make test

# Lint code
make lint

# Format code
make format

# View docker logs
make docker-logs

# Stop all services
make docker-down

# Clean cache
make clean
```

## 📝 Ingestion Details

The ingestion pipeline:

1. **Load** - PDF via `PyPDFLoader`
2. **Split** - `RecursiveCharacterTextSplitter` (500 chars, 50 overlap)
3. **Embed** - OpenAI `text-embedding-3-small` (1536 dims)
4. **Store** - Qdrant with COSINE similarity

```bash
# Ingest single file
python -m src.ingestion data/document.pdf

# Ingest with collection recreate
python -m src.ingestion data/document.pdf --recreate

# Ingest multiple files programmatically
from src.ingestion import ingest_multiple_documents
ingest_multiple_documents(["data/doc1.pdf", "data/doc2.pdf"])
```

## 🔒 Production Checklist

- [ ] Set strong `OPENAI_API_KEY` in secrets manager
- [ ] Use managed Qdrant (Qdrant Cloud) with TLS
- [ ] Use managed Redis (Redis Cloud, Azure Cache) with TLS
- [ ] Enable authentication on API (JWT/OAuth)
- [ ] Configure rate limiting
- [ ] Set up monitoring (Prometheus + Grafana)
- [ ] Configure log aggregation
- [ ] Run multiple API replicas behind load balancer
- [ ] Set up backup/restore for Qdrant
- [ ] Use non-root user in container (already configured)

## 🐛 Troubleshooting

| Issue | Solution |
|-------|----------|
| `Connection refused` Qdrant | `docker run -d -p 6333:6333 qdrant/qdrant` |
| `Connection refused` Redis | `docker run -d -p 6379:6379 redis:7-alpine` |
| `Invalid API key` | Check `OPENAI_API_KEY` in `.env` |
| `Collection not found` | Run ingestion: `make run-ingestion PDF=data/file.pdf` |
| Empty results | Verify PDF has extractable text, adjust `CHUNK_SIZE` |
| Slow queries | Ensure Redis is running for caching |
| `ModuleNotFoundError` | Run `make install` or `pip install -r requirements.txt` |

## 📚 Extending the System

### Add Document Types
```python
# In ingestion.py
from langchain_community.document_loaders import (
    TextLoader, CSVLoader, UnstructuredWordDocumentLoader
)
```

### Custom Prompt
Modify `SYSTEM_PROMPT` and `USER_PROMPT` in `chain.py`.

### Hybrid Search
Extend `retriever.py` to combine vector + keyword (BM25) search.

### Authentication
Add FastAPI middleware for JWT/OAuth.

## 📄 License

MIT License - Feel free to use in your projects.

---

**Need help?** Check [HOW_IT_WORKS.md](HOW_IT_WORKS.md) for a full walkthrough of how the system works, how to run it, and troubleshooting; see also [ARCHITECTURE.md](ARCHITECTURE.md) for the original design notes.