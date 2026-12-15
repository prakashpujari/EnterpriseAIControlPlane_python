# How It Works — Enterprise RAG System

A guide for engineers who are new to this codebase: what the system does,
how a request flows through it, how to run it locally, and how to
troubleshoot the failures you are most likely to hit.

> Companion docs: [README.md](README.md) (quick start),
> [ARCHITECTURE.md](ARCHITECTURE.md) (original design notes — parts of it
> still describe the older OpenAI-only setup; this document reflects the
> current implementation).

---

## 1. What this system is

A **Retrieval-Augmented Generation (RAG)** service: you index documents
once, then ask questions in natural language. Instead of the LLM answering
from memory, the system first searches your documents for relevant chunks
and passes only those chunks to the LLM as context, then returns the
answer **with the source documents it was based on**.

The current, verified runtime stack (no OpenAI required at runtime):

| Role            | Component                                                        | Where it runs        |
|-----------------|------------------------------------------------------------------|----------------------|
| API server      | FastAPI (`src/main.py`, port 8000)                               | this machine / Docker |
| LLM (answers)   | **Groq** — `openai/gpt-oss-20b` (key from environment variable)  | Groq cloud           |
| Embeddings      | **NVIDIA Nemotron-3.5-Embed-1B-BF16**, local (2048 dimensions)   | this machine (CPU/GPU) |
| Vector database | **Qdrant** — collection `rag_docs`, or embedded local mode       | local path `./qdrant_data`, a Qdrant server, or Qdrant Cloud |
| Cache           | **Redis** (query→answer cache, TTL 1 hour)                       | localhost:6379 / Docker |

OpenAI remains supported as an alternative LLM (`LLM_MODEL=gpt-4o`) and
embedding provider (`text-embedding-3-small`, 1536d) — see
[Configuration](#7-configuration-reference).

```mermaid
flowchart TD
    subgraph ingestion [Offline: ingestion]
        PDF[PDF / TXT / MD file<br/>in data/] --> SPLIT[Text splitter<br/>500 chars, 50 overlap]
        SPLIT --> EMB1[Nemotron-3.5-Embed-1B<br/>local, 2048d]
        EMB1 --> QDRANT[(Qdrant<br/>collection: rag_docs)]
    end

    CLIENT[Client] -->|POST /query| API[FastAPI src/main.py]
    API -->|1. hash query, check cache| REDIS[(Redis)]
    REDIS -->|hit| API
    REDIS -->|miss| CHAIN[QA chain src/chain.py]
    CHAIN -->|2. embed question locally| EMB2[Nemotron embeddings]
    EMB2 -->|3. vector similarity search, top-k=5| QDRANT
    QDRANT -->|4. top chunks + metadata| CHAIN
    CHAIN -->|5. prompt = context + question| GROQ[Groq<br/>gpt-oss-20b]
    GROQ -->|6. grounded answer| CHAIN
    CHAIN -->|7. answer + sources| API
    API -->|8. store in cache, return JSON| CLIENT
```

### Screenshots (live system)

Captured against the locally running system (backend on
`http://localhost:8000`, React test UI on `http://localhost:5173`):

**React test UI — initial state.** The health indicator shows the API,
Qdrant (collection `rag_docs`), and Redis all connected; sample-question
chips and the free-text question box are ready for a query.

![React test UI initial state: API healthy, Qdrant and Redis connected, sample question chips and question box](screenshots/01-react-ui.png)

**React test UI — answered state.** After asking, the UI shows the
grounded answer with its inline citation, the source document, response
latency, and a `CACHE` badge (this exact question had been asked before
within the 1-hour TTL, so it was served from Redis in 36 ms — a first-time
question shows `COMPUTED` instead).

![React test UI answered state: CACHE badge, 36 ms, answer "Employees receive 25 days of paid annual leave per year" with source data/sample_policy.txt](screenshots/02-react-ui-answer.png)

**FastAPI Swagger/OpenAPI docs** (`http://localhost:8000/docs`) — the two
endpoints (`GET /health`, `POST /query`) and the request/response schemas.

![Swagger UI for the Enterprise RAG API showing GET /health, POST /query, and the schemas](screenshots/03-api-docs.png)

---

## 2. The two lifecycles

### 2.1 Ingestion (run once per document set)

```
python -m src.ingestion data/sample_policy.txt --recreate
```

1. **Load** — `PyPDFLoader` for `.pdf`, `TextLoader` for `.txt`/`.md`
   (`src/ingestion.py`).
2. **Split** — `RecursiveCharacterTextSplitter`, chunk size 500 chars,
   overlap 50, so a sentence split across chunks still appears whole in
   at least one chunk.
3. **Embed** — every chunk is turned into a 2048-number vector by the
   local Nemotron model (`get_embeddings()` in `src/retriever.py`).
   First run downloads the weights from HuggingFace (~2 GB, cached
   afterwards in `~/.cache/huggingface`).
4. **Store** — chunks + metadata (`source`, `page`) are upserted into
   Qdrant in batches of 100. With `--recreate` the `rag_docs` collection
   is deleted and re-created first (COSINE distance, dimension from
   `EMBEDDING_DIM`) — required whenever you change the embedding model,
   because the vector dimension changes (1536 for OpenAI small,
   **2048 for Nemotron-1B**, 384 for MiniLM).

### 2.2 Query (every API request)

Step-by-step for `POST /query {"query": "..."}` (`src/main.py`):

1. **Validate** — empty/whitespace queries are rejected (400).
2. **Cache lookup** — the query text is SHA-256-hashed
   (`rag:query:<hash>`) and looked up in Redis. Exact-match only.
3. **Retrieve once** — the question is embedded locally and Qdrant
   returns the `TOP_K` (default 5) nearest chunks. This retrieval is
   done **exactly once** per query (see “single retrieval” note in
   [§4.4](#44-qa-chain-srchainpy)).
4. **Generate** — the chunks are formatted as `[Doc i] Source:…, Page:…`
   context and sent with the question to the LLM under a strict system
   prompt: *answer only from context; if it isn’t there, say you don’t
   know*.
5. **Respond** — answer + deduped `(source, page)` list; the result is
   written to Redis with `CACHE_TTL` (default 3600 s) and returned as
   `{"source": "computed"|"cache", "result": {...}}`. A repeat of the
   same query returns `"source": "cache"` without touching the LLM.

Failure behavior is deliberate: if Redis is down the API still answers
(uncached); if Qdrant/LLM init fails at startup the API still serves
`/health` and `/query` returns `503` until dependencies recover
(“degraded mode” in `lifespan`).

---

## 3. File map

| File                 | Responsibility |
|----------------------|----------------|
| `src/config.py`      | All settings, provider validation, `.env` vs environment precedence |
| `src/ingestion.py`   | CLI + functions to load, split, embed, and index documents |
| `src/retriever.py`   | Qdrant client/connection modes, embeddings factory, similarity retriever, collection helpers |
| `src/chain.py`       | Prompt templates, LCEL chain, `QAChain` wrapper returning answer + sources |
| `src/main.py`        | FastAPI app: `/health`, `/query`, Redis cache, startup/shutdown |
| `test_rag.py`        | End-to-end smoke test (config → Qdrant → Redis → chain → query) |
| `data/`              | Documents to index; ships with `sample_policy.txt` |
| `docker-compose.yml` | Qdrant + Redis + API containers (defaults are the OpenAI path — see §9) |
| `.env.example`       | Every setting with safe placeholder values |

---

## 4. Component details

### 4.1 Configuration (`src/config.py`)

Settings are read **once, at import time**, from (in order):
environment variables, then `.env` via `load_dotenv()`. Two subtleties
worth knowing:

- **Secrets vs choices:** API keys (`OPENAI_API_KEY`, `GROQ_API_KEY`,
  `QDRANT_API_KEY`) are taken from the environment when present.
  Non-secret choices (`LLM_PROVIDER`, `GROQ_MODEL`,
  `EMBEDDING_PROVIDER`, `EMBEDDING_DIM`, `QDRANT_PATH`, …) are taken
  from `.env` even if a stale environment variable exists — this fixes
  the real bug where an old `GROQ_MODEL=llama-3.3-70b-versatile`
  environment variable kept overriding the new model in `.env`.
- **Validation is provider-aware:** Groq LLM needs `GROQ_API_KEY`;
  an OpenAI key is required only if the OpenAI LLM *or* OpenAI
  embeddings are in use. Placeholder values from `.env.example`
  (`your_groq_api_key_here`, etc.) count as “not set” and fail fast
  with a clear message instead of a confusing 401 later.

### 4.2 Embeddings (`get_embeddings()` in `src/retriever.py`)

| `EMBEDDING_PROVIDER` | Model | Dim | Cost/key |
|----------------------|-------|-----|----------|
| `local` | `LOCAL_EMBEDDING_MODEL`, default MiniLM; this project uses `nvidia/Nemotron-3.5-Embed-1B-BF16` | **2048** for Nemotron-1B | free after one-time download; no key |
| `openai` (default in code) | `EMBEDDING_MODEL=text-embedding-3-small` | 1536 | OpenAI API key |

Nemotron specifics: it is a multimodal (Mistral3) model with
sentence-transformers config (`query:`/`passage:` prompts, mean
pooling). It needs a recent `transformers` (≥ 5.x for its `ministral3`
config — older versions fail with `KeyError: 'ministral3'`) and is
loaded with `low_cpu_mem_usage=True` to avoid Windows’ paging-file
error (`os error 1455`) when memory-mapping large safetensors.

**Invariant:** `EMBEDDING_DIM` must equal the model’s output dimension,
and the existing Qdrant collection must be recreated (`--recreate`)
whenever the embedding model changes.

### 4.3 Retriever & Qdrant connection modes (`src/retriever.py`)

`get_qdrant_client()` picks a mode by precedence:

1. **`QDRANT_PATH` set** → embedded local mode (`./qdrant_data`
   persists on disk; `:memory:` is throwaway). No Docker needed.
2. **`QDRANT_URL` set to a real value** → Qdrant Cloud
   (`url` + `api_key`). Sample placeholders
   (`https://your-cluster.qdrant.io:6333`, `your_qdrant_api_key_here`)
   are detected and ignored.
3. Otherwise → server at `QDRANT_HOST:QDRANT_PORT` (Docker/manually
   run Qdrant).

The client is a process-wide singleton, but only cached **after** a
successful connection, so a failed attempt is retried next call instead
of caching a dead client forever.

### 4.4 QA chain (`src/chain.py`)

- **Prompt contract:** system prompt instructs the model to answer
  *only* from context and to say
  `"I don't know based on the provided documents."` otherwise; user
  prompt is `Context: … Question: … Answer:`.
- **LCEL wiring:** a `RunnableParallel` extracts the question with
  `itemgetter("question")` for both branches (retrieval branch and
  pass-through), then `prompt | llm | StrOutputParser`. (Each parallel
  branch receives the whole input dict — forgetting `itemgetter` is
  the classic bug here: the retriever would receive a dict instead of
  a string.)
- **Single retrieval:** `invoke_with_sources()` embeds/searches
  **once**, formats those exact docs as context, generates, and
  returns them as `source_documents`. Earlier code retrieved twice
  (two embedding calls, and the reported sources could differ from
  the context actually used).
- **`QAChain` wrapper:** LangChain 1.x `RunnableSequence` is a
  pydantic model that rejects attached attributes, so
  `invoke_with_sources`/`retriever` live on a small wrapper class
  instead of being bolted onto the LCEL chain.

LLM selection: `LLM_PROVIDER=groq` → `ChatGroq(model=GROQ_MODEL)`;
otherwise `ChatOpenAI(model=LLM_MODEL)`. Groq serves chat models only
— it has **no embeddings API**, which is why embeddings are local
(Nemotron) or OpenAI in every configuration.

### 4.5 API (`src/main.py`)

| Endpoint | Behavior |
|----------|----------|
| `GET /health` | `{"status": "healthy", "services": {"redis": …, "qdrant": …}, "collection": …}` — `qdrant` is `collection_missing` if the collection doesn’t exist yet |
| `POST /query` | Body `{"query": "…"} up to 2000 chars`. Response: `{"source": "computed"\|"cache", "result": {"answer": "…", "sources": [{"source": "data/sample_policy.txt", "page": 0}]}}`. Errors: 400 empty query, 503 chain not initialized, 500 generation failure |

Startup (`lifespan`) validates config, warns if the collection is
missing, initializes the chain, and connects Redis — failures in the
chain step log an error and continue in degraded mode rather than
crashing the process.

---

## 5. Run it locally (verified path)

Prerequisites: Python 3.12/3.13, network access on first run (model
download + Groq API), and Redis on `localhost:6379` (the API degrades
gracefully without it, but caching needs it). **No Docker or Qdrant
server required** — Qdrant runs embedded from `./qdrant_data`.

```powershell
# 1. Install dependencies (in your venv)
pip install -r requirements.txt
pip install transformers sentence-transformers langchain-huggingface  # local embeddings

# 2. Configure .env from .env.example; verified local settings:
#    LLM_PROVIDER=groq
#    GROQ_MODEL=openai/gpt-oss-20b
#    EMBEDDING_PROVIDER=local
#    LOCAL_EMBEDDING_MODEL=nvidia/Nemotron-3.5-Embed-1B-BF16
#    EMBEDDING_DIM=2048
#    QDRANT_PATH=./qdrant_data

# 3. Provide the Groq key via the ENVIRONMENT (not .env):
$env:GROQ_API_KEY = "<your-groq-key>"        # PowerShell, this terminal
#    …or persist it: setx GROQ_API_KEY "<your-groq-key>"  (new terminals see it)

# 4. Ingest the sample document (first run downloads Nemotron weights)
python -m src.ingestion data/sample_policy.txt --recreate
#    → ✓ Ingestion complete: 3 chunks indexed

# 5. End-to-end smoke test
python test_rag.py
#    → ✓ PASS ×5, "🎉 All tests passed!"

# 6. Run the API
uvicorn src.main:app --reload --port 8000
```

Ask it something (PowerShell):

```powershell
Invoke-RestMethod -Method Post http://localhost:8000/query `
  -ContentType "application/json" `
  -Body '{"query": "How many days of annual leave do employees get?"}'
# → answer: "Employees receive **25 days** of paid annual leave per year.【Doc 1】"
# → source: "computed" first time, "cache" when repeated within the hour
```

Interactive OpenAPI docs: <http://localhost:8000/docs>.

Alternatives: replace `data/sample_policy.txt` with your own
`.pdf`/`.txt`/`.md`, e.g.
`python -m src.ingestion data/your_policy.pdf --recreate` (omit
`--recreate` to append to an existing collection).

---

## 6. Configuration reference

| Variable | Default | Meaning |
|----------|---------|---------|
| `LLM_PROVIDER` | `openai` | `openai` or `groq` |
| `GROQ_API_KEY` | — (env) | Required when `LLM_PROVIDER=groq`; keep in environment, not `.env` |
| `GROQ_MODEL` | `openai/gpt-oss-20b` | A model your Groq key can access (check `GET https://api.groq.com/openai/v1/models`) |
| `LLM_MODEL` | `gpt-4o` | OpenAI chat model |
| `LLM_TEMPERATURE` | `0` | Deterministic answers by default |
| `EMBEDDING_PROVIDER` | `openai` | `openai` or `local` |
| `LOCAL_EMBEDDING_MODEL` | `sentence-transformers/all-MiniLM-L6-v2` | HuggingFace model id for local embeddings |
| `EMBEDDING_MODEL` | `text-embedding-3-small` | OpenAI embedding model |
| `EMBEDDING_DIM` | `1536` | **Must match the embedding model** (Nemotron-1B → 2048) |
| `OPENAI_API_KEY` | — | Required only for OpenAI LLM/embeddings |
| `QDRANT_PATH` | *(empty)* | Embedded local Qdrant path (`./qdrant_data` / `:memory:`); highest precedence |
| `QDRANT_URL` / `QDRANT_API_KEY` | placeholders | Qdrant Cloud; placeholders are ignored |
| `QDRANT_HOST` / `QDRANT_PORT` | `localhost` / `6333` | Qdrant server (Docker/manually run) |
| `COLLECTION_NAME` | `rag_docs` | Qdrant collection |
| `REDIS_HOST` / `REDIS_PORT` | `localhost` / `6379` | Cache |
| `CACHE_TTL` | `3600` | Seconds a cached answer lives |
| `TOP_K` | `5` | Chunks retrieved per query |
| `CHUNK_SIZE` / `CHUNK_OVERLAP` | `500` / `50` | Ingestion splitting |

---

## 7. Troubleshooting

| Symptom | Cause & fix |
|---------|-------------|
| `401 Incorrect API key` (OpenAI) | Only hit on the OpenAI path. Use a valid `OPENAI_API_KEY`, or the Groq+local path in §5. Note config *presence* checks only reject empty/placeholder keys — a well-formed but wrong key fails here, at first call. |
| `404 model_not_found` from Groq | The configured `GROQ_MODEL` was retired or isn’t available to your key (e.g. `llama-3.3-70b-versatile`). List yours with `GET /v1/models` on the Groq API and set `GROQ_MODEL` in `.env` (`.env` wins over a stale `GROQ_MODEL` environment variable). |
| `503 QA chain not initialized` | Chain init failed at startup (often Qdrant unreachable or a provider key missing). Check `/health`, then the server logs — the real error is logged at startup; degraded mode keeps `/health` up. |
| `KeyError: 'ministral3'` loading Nemotron | `transformers` too old. Upgrade: `pip install -U transformers` (≥5.x works). |
| `os error 1455` / paging file too small | Windows memory-mapping large safetensors. Already handled via `low_cpu_mem_usage=True` in `get_embeddings()`; if you load models elsewhere, apply the same. |
| Collection dimension mismatch / empty answers after switching embedding model | Recreate: `python -m src.ingestion <file> --recreate` with the correct `EMBEDDING_DIM` for the new model. Old-dimension vectors cannot be queried with a new-dimension model. |
| `Collection rag_docs not found` at chain init | True server mode: run ingestion first. Local mode: check `QDRANT_PATH` points at the same `./qdrant_data` you ingested into. |
| Slow set of answers identical every time | Redis cache is working (exact-query match, 1 h TTL). Flush Redis or change the wording to recompute. |
| `UnicodeEncodeError` printing emoji/citations in a Windows terminal | Console codepage cp1252. Scripts reconfigure stdout to UTF-8; for your own commands run `chcp 65001` or `$OutputEncoding = [System.Text.Encoding]::UTF8`. |
| Answers say “I don't know…” | The right chunks weren’t retrieved: check the document actually ingested (`test_rag.py` shows point count), raise `TOP_K`, or improve chunking for your document type. Also text files have no pages — sources report `page: 0`. |

---

## 8. Security notes

- **`.env` is gitignored** and must never be committed; neither are
  `.vscode/.claude/` local settings (they can contain API keys and
  GitHub secret-scanning blocks pushes containing them — this happened
  once, see git history around the first push).
- Prefer supplying secrets via **environment variables**
  (`GROQ_API_KEY`, `QDRANT_API_KEY`) rather than `.env` values.
- The API itself has **no authentication or rate limiting** — fine for
  local/trusted-network use; add auth middleware before exposing it.

## 9. Docker deployment (current state)

`docker compose up -d` starts Qdrant (6333), Redis (6379), and the API
(8000) with healthchecks. Caveats: the compose file’s API environment
still defaults to the OpenAI path (`OPENAI_API_KEY`, service-host names
for Qdrant/Redis) and does not pass `LLM_PROVIDER=groq` / Groq keys, nor
pre-download the local embedding model. To run the Groq+local-embedding
stack in Docker you would pass `GROQ_API_KEY` + provider settings
through `environment:` and accept a first-boot model download inside
the container (or a mounted HuggingFace cache volume).

## 10. Extending it

- **New document types:** add a loader branch in `ingest_documents()`
  (`src/ingestion.py`) — e.g. docx/HTML loaders from
  `langchain_community.document_loaders`.
- **Better retrieval:** hybrid search (vector + BM25), reranking, or
  per-collection filtering in `get_retriever()` (`src/retriever.py`).
- **Different local embedding model:** set `LOCAL_EMBEDDING_MODEL` +
  matching `EMBEDDING_DIM`, re-ingest with `--recreate`.
- **Streaming answers:** switch the `/query` handler to the chain’s
  `astream` and return a `StreamingResponse`.

## 11. Production runbook: updating documents without stale answers

Stale answers happen when the three layers disagree — source document,
Qdrant (vector + payload), and the Redis answer cache. Remember:

- **Never edit points in the Qdrant dashboard in production.** It changes
  the payload text but not the vector, creating drift. The dashboard is
  for viewing; the source file is the only truth.
- **Any text change must be re-ingested** (regenerates vector + payload
  together) **and followed by cache invalidation** — otherwise repeat
  questions keep serving the old cached answer until the 1-hour TTL runs out.
- **Never `--recreate` without a backup first** — it deletes the collection.

### Worked example: sick leave 10 → 11 days

Setup in PowerShell (project root):

```powershell
$env:QDRANT_URL = "<your-cluster-endpoint>"
$env:QDRANT_API_KEY = "<your-qdrant-key>"
$H = @{ "api-key" = $env:QDRANT_API_KEY }
```

**1. Snapshot the collection (cluster-side restore point)**

```powershell
Invoke-RestMethod -Method Put -Uri "$env:QDRANT_URL/collections/rag_docs/snapshots" -Headers $H
# → note result.name, e.g. "rag_docs-1765abc.snapshot"
Invoke-RestMethod -Method Get -Uri "$env:QDRANT_URL/collections/rag_docs/snapshots" -Headers $H  # verify listed
```

**2. Export a portable backup (vectors + payloads to a JSON file)**

Scroll the collection with `with_vectors=True` (paginated via
`next_page_offset`) and save `{"collection": ..., "points": [{id, vector,
payload}, ...]}` to e.g. `backups/rag_docs_backup_<timestamp>.json`
(`backups/` is gitignored). Verify the file exists and reports the
expected point count before continuing — this is your portable restore
path if snapshots are unavailable.

**3. Edit the source document** (`data/sample_policy.txt`:
`10 days` → `11 days`) and version it (git commit).

**4. Recreate + re-ingest**

```powershell
python -m src.ingestion data/sample_policy.txt --recreate
# → ✓ Ingestion complete: 3 chunks indexed
```

**5. Verify in Qdrant** — `rag_docs` shows 3 points, 2048d Cosine, the
sick-leave payload now says **11**, and its vector differs from the
backup export (proof it was re-embedded, not just re-texted).

**6. Purge the stale cache entry** for affected questions:

```powershell
python -c "import redis,hashlib; q=b'How many days of sick leave are available?'; k='rag:query:'+hashlib.sha256(q).hexdigest()[:32]; print(redis.Redis().delete(k))"
# → 1
```

(In production delete `rag:query:*` keys in batches via `SCAN`; never
`FLUSHALL` a shared Redis.)

**7. Verify in the UI** — `http://localhost:5173`: fresh ask shows
**COMPUTED** + "11 days"; repeating shows **CACHE** + "11 days".

**8. Roll back if needed**

- *Snapshot:* `PUT /collections/rag_docs/snapshots/<snapshot-name>/recover`
  with body `{"priority":"snapshot"}`.
- *Portable:* upsert the backup JSON back
  (`client.upsert("rag_docs", points=[PointStruct(id, vector, payload), ...])`),
  revert the source file, purge the cache again (step 6), and re-ask —
  you should get the old answer back.

### Diagnosing a reported stale answer

1. UI badge `CACHE` → cache problem; `COMPUTED` → look deeper.
2. Check the Qdrant payload: correct text? If not, ingestion didn't run.
3. Text correct but vector old (dashboard edit) → re-ingest (step 4).
4. Bypass test: reword the question — a fresh wording skips the cache;
   a correct fresh answer confirms it was only caching.

### Pre-publish checklist

```
☐ Source document edited & versioned        ☐ Cache invalidated (purge/version bump)
☐ Qdrant snapshot taken                      ☐ /health green
☐ Portable backup exported & verified        ☐ UI: fresh = COMPUTED + new answer
☐ Re-ingested (vector + payload together)    ☐ UI: repeat = CACHE + new answer
☐ Ingestion chunk count checked              ☐ Rollback path ready (snapshot + old doc)
```

Longer-term improvements worth adding: purge/version-bump the cache
automatically at the end of ingestion, deterministic point IDs for
idempotent re-ingestion (current random IDs duplicate chunks if you
re-ingest without `--recreate`), and blue/green collections
(`rag_docs_v2` + alias swap) instead of in-place `--recreate`.
