"""QA Chain module for RAG pipeline."""
from operator import itemgetter

from langchain_openai import ChatOpenAI
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.runnables import RunnableParallel
from langchain_core.output_parsers import StrOutputParser
from src.retriever import get_retriever
from src.config import get_settings
import logging

logger = logging.getLogger(__name__)

_settings = get_settings()

# System prompt for grounded answers
SYSTEM_PROMPT = """You are a helpful assistant that answers questions based ONLY on the provided context.

Rules:
1. Use ONLY the information from the context to answer.
2. If the answer is not in the context, say "I don't know based on the provided documents."
3. Be concise and accurate.
4. Cite relevant parts of the context when answering.
"""

# User prompt template
USER_PROMPT = """Context:
{context}

Question: {question}

Answer:"""


def format_docs(docs) -> str:
    """Format retrieved documents into context string."""
    if not docs:
        return "No relevant documents found."
    formatted = []
    for i, doc in enumerate(docs, 1):
        source = doc.metadata.get("source", "unknown")
        page = doc.metadata.get("page", doc.metadata.get("page_number", "N/A"))
        formatted.append(f"[Doc {i}] Source: {source}, Page: {page}\n{doc.page_content}")
    return "\n\n---\n\n".join(formatted)


class QAChain:
    """Thin wrapper around the LCEL chain.

    A plain wrapper is needed because RunnableSequence (a pydantic
    model in LangChain 1.x) rejects arbitrary attribute assignment,
    so invoke_with_sources/retriever cannot be attached to it directly.
    """

    def __init__(self, chain, generation_chain, retriever):
        self._chain = chain
        self._generation_chain = generation_chain
        self.retriever = retriever

    def invoke(self, inputs, **kwargs):
        """Run the full LCEL chain: {"question": str} -> answer str."""
        return self._chain.invoke(inputs, **kwargs)

    def invoke_with_sources(self, inputs: dict) -> dict:
        """
        Answer a question and return the source documents used.

        Retrieves ONCE, so the returned sources are exactly the docs
        used as context (no second embedding/search round-trip).
        """
        question = inputs["question"]
        docs = self.retriever.invoke(question)
        answer = self._generation_chain.invoke(
            {"context": format_docs(docs), "question": question}
        )
        return {"result": answer, "source_documents": docs}


def get_qa_chain() -> QAChain:
    """
    Create the RAG chain using LangChain Expression Language (LCEL).

    Returns:
        A QAChain accepting {"question": str}; use .invoke() for the
        answer string or .invoke_with_sources() for answer + sources.
    """
    # Initialize LLM (Groq when LLM_PROVIDER=groq, otherwise OpenAI)
    if (_settings.LLM_PROVIDER or "openai").strip().lower() == "groq":
        from langchain_groq import ChatGroq

        llm = ChatGroq(
            model=_settings.GROQ_MODEL,
            temperature=_settings.LLM_TEMPERATURE,
            groq_api_key=_settings.GROQ_API_KEY,
        )
        logger.info("Using Groq LLM: %s", _settings.GROQ_MODEL)
    else:
        llm = ChatOpenAI(
            model=_settings.LLM_MODEL,
            temperature=_settings.LLM_TEMPERATURE,
            openai_api_key=_settings.OPENAI_API_KEY,
        )

    # Create prompt template
    prompt = ChatPromptTemplate.from_messages([
        ("system", SYSTEM_PROMPT),
        ("human", USER_PROMPT),
    ])

    # Get retriever
    retriever = get_retriever(top_k=_settings.TOP_K)

    # Build chain using LCEL (modern LangChain approach)
    # This replaces the deprecated RetrievalQA.from_chain_type.
    # Each parallel branch receives the full input dict, so branches
    # must extract the question text with itemgetter before use.
    generation_chain = prompt | llm | StrOutputParser()
    chain = (
        RunnableParallel(
            context=itemgetter("question") | retriever | format_docs,
            question=itemgetter("question"),
        )
        | generation_chain
    )

    model_name = (
        _settings.GROQ_MODEL
        if (_settings.LLM_PROVIDER or "openai").strip().lower() == "groq"
        else _settings.LLM_MODEL
    )
    logger.info("QA chain initialized with model: %s", model_name)
    return QAChain(chain, generation_chain, retriever)