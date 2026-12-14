"""Document ingestion pipeline for RAG system."""
import os
import logging
from langchain_community.document_loaders import PyPDFLoader, TextLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_qdrant import QdrantVectorStore
from qdrant_client.http.models import Distance, VectorParams
from qdrant_client.http.exceptions import UnexpectedResponse
from src.config import get_settings
from src.retriever import get_qdrant_client, get_embeddings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

_settings = get_settings()


def ingest_documents(pdf_path: str, recreate: bool = False) -> int:
    """
    Load a PDF document, split into chunks, and upsert into Qdrant.

    Args:
        pdf_path: Path to the PDF file.
        recreate: If True, delete and recreate the collection.

    Returns:
        Number of chunks ingested.

    Raises:
        FileNotFoundError: If PDF file doesn't exist.
        ValueError: If required settings are missing.
    """
    if not os.path.exists(pdf_path):
        raise FileNotFoundError(
            f"File not found: {pdf_path}. "
            f"Please place your PDF in the data/ directory or provide a valid path."
        )

    logger.info("Starting ingestion for: %s", pdf_path)

    # 1. Load document (PDF, or plain text / Markdown)
    lower_path = pdf_path.lower()
    if lower_path.endswith(".pdf"):
        loader = PyPDFLoader(pdf_path)
    elif lower_path.endswith((".txt", ".md")):
        loader = TextLoader(pdf_path, encoding="utf-8")
    else:
        raise ValueError(f"Unsupported file type: {pdf_path} (expected .pdf, .txt, or .md)")
    documents = loader.load()
    logger.info("Loaded %d pages/sections from %s", len(documents), pdf_path)

    if not documents:
        logger.warning("No content extracted from PDF")
        return 0

    # 2. Split into chunks with overlap
    text_splitter = RecursiveCharacterTextSplitter(
        chunk_size=_settings.CHUNK_SIZE,
        chunk_overlap=_settings.CHUNK_OVERLAP,
        separators=["\n\n", "\n", " ", ""],
        length_function=len,
    )
    chunks = text_splitter.split_documents(documents)
    logger.info("Split into %d chunks", len(chunks))

    if not chunks:
        logger.warning("No chunks created from document")
        return 0

    # 3. Generate embeddings and store in Qdrant
    #    (OpenAI, or local HuggingFace when EMBEDDING_PROVIDER=local)
    embeddings = get_embeddings()

    # Shared client: honours QDRANT_PATH (local mode) or QDRANT_HOST/PORT (server)
    client = get_qdrant_client()

    # Handle collection creation/recreation
    collection_exists = False
    try:
        collections = client.get_collections().collections
        collection_exists = any(c.name == _settings.COLLECTION_NAME for c in collections)
    except UnexpectedResponse:
        pass

    if recreate or not collection_exists:
        logger.info("Creating collection: %s", _settings.COLLECTION_NAME)
        if collection_exists:
            client.delete_collection(collection_name=_settings.COLLECTION_NAME)
        client.create_collection(
            collection_name=_settings.COLLECTION_NAME,
            vectors_config=VectorParams(
                size=_settings.EMBEDDING_DIM,
                distance=Distance.COSINE,
            ),
        )
    else:
        logger.info("Using existing collection: %s", _settings.COLLECTION_NAME)

    # Create vector store and add documents
    vector_store = QdrantVectorStore(
        client=client,
        collection_name=_settings.COLLECTION_NAME,
        embedding=embeddings,
    )

    # Add documents in batches for better performance
    batch_size = 100
    for i in range(0, len(chunks), batch_size):
        batch = chunks[i : i + batch_size]
        vector_store.add_documents(batch)
        logger.info("Ingested batch %d/%d (%d chunks)", i // batch_size + 1, (len(chunks) + batch_size - 1) // batch_size, len(batch))

    logger.info("Successfully ingested %d chunks from %s into Qdrant", len(chunks), pdf_path)
    return len(chunks)


def ingest_multiple_documents(pdf_paths: list[str], recreate: bool = False) -> int:
    """
    Ingest multiple PDF documents.

    Args:
        pdf_paths: List of PDF file paths.
        recreate: If True, recreate collection on first document only.

    Returns:
        Total number of chunks ingested.
    """
    total_chunks = 0
    for i, path in enumerate(pdf_paths):
        # Only recreate on first document if requested
        should_recreate = recreate and i == 0
        chunks = ingest_documents(path, recreate=should_recreate)
        total_chunks += chunks
    return total_chunks


if __name__ == "__main__":
    import sys

    # Windows consoles default to cp1252, which can't encode ✓/✗ below
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    # Default to the bundled sample document if no argument provided
    if len(sys.argv) > 1:
        pdf_path = sys.argv[1]
    else:
        pdf_path = "data/sample_policy.txt"

    try:
        # Allow recreate flag
        recreate = "--recreate" in sys.argv
        count = ingest_documents(pdf_path, recreate=recreate)
        print(f"✓ Ingestion complete: {count} chunks indexed")
    except FileNotFoundError as e:
        print(f"✗ Error: {e}")
        print("Usage: python -m src.ingestion [path/to/pdf] [--recreate]")
        sys.exit(1)
    except Exception as e:
        print(f"✗ Ingestion failed: {e}")
        sys.exit(1)