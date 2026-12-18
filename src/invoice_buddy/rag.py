from contextlib import nullcontext

from sqlalchemy import select

from invoice_buddy.database import SessionLocal
from invoice_buddy.db_models import InvoiceDB
from invoice_buddy.embeddings import embed_query, embed_texts, tokenizer
from invoice_buddy.vector_store import (
    add_documents,
    search_documents,
)

DEFAULT_CHUNK_SIZE = 180
DEFAULT_CHUNK_OVERLAP = 40
DEFAULT_MAX_DISTANCE = 1.0


def chunk_text(
    text: str,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[str]:
    if chunk_size <= 0:
        raise ValueError("chunk_size must be greater than zero.")

    if chunk_overlap < 0:
        raise ValueError("chunk_overlap cannot be negative.")

    if chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be smaller than chunk_size.")

    words = text.split()

    if not words:
        return []

    chunks = []
    start = 0
    step = chunk_size - chunk_overlap

    while start < len(words):
        end = min(start + chunk_size, len(words))

        chunk = " ".join(words[start:end]).strip()

        if chunk:
            chunks.append(chunk)

        if end == len(words):
            break

        start += step

    return chunks


def page_chunks(text: str):
    """Overlap by 40 wordpieces, keeping every chunk inside MiniLM's context."""
    for number, page in enumerate(text.split("\f"), start=1):
        offsets = tokenizer().encode(page, add_special_tokens=False).offsets
        for start in range(0, len(offsets), 200):
            end = min(len(offsets), start + 240)
            yield number, page[offsets[start][0] : offsets[end - 1][1]]
            if end == len(offsets):
                break


def index_invoice_text(
    invoice_number: str, vendor: str, text: str, *, session=None
) -> int:
    pieces = list(page_chunks(text))
    if not pieces:
        raise ValueError("No indexable text in this PDF.")
    pages, chunks = zip(*pieces)
    embeddings = embed_texts(list(chunks))
    with nullcontext(session) if session is not None else SessionLocal.begin() as db:
        invoice_id = db.execute(
            select(InvoiceDB.id).filter_by(invoice_number=invoice_number, vendor=vendor)
        ).scalar_one()
        add_documents(
            session=db,
            invoice_id=invoice_id,
            documents=list(chunks),
            embeddings=embeddings,
            pages=list(pages),
        )
    return len(chunks)


def search_invoice_text(
    query: str,
    n_results: int = 5,
    min_distance: float = DEFAULT_MAX_DISTANCE,
    invoice_number: str | None = None,
    *,
    session=None,
    scope=None,
) -> list[dict]:
    if n_results <= 0:
        raise ValueError("n_results must be greater than zero.")

    if min_distance < 0:
        raise ValueError("min_distance cannot be negative.")

    query = query.strip()

    if not query:
        return []

    query_embedding = embed_query(query)

    results = search_documents(
        query_embedding=query_embedding,
        query=query,
        session=session,
        n_results=n_results,
        where={
            **(scope or {}),
            **({"invoice_number": invoice_number} if invoice_number else {}),
        },
    )

    return [result for result in results if result["distance"] <= min_distance]


def format_search_results(
    results: list[dict],
) -> str:
    if not results:
        return "No relevant invoice information was found."

    sections = []

    for index, result in enumerate(results, start=1):
        metadata = result["metadata"]

        invoice_number = metadata.get(
            "invoice_number",
            "Unknown",
        )

        vendor = metadata.get(
            "vendor",
            "Unknown",
        )

        chunk_index = metadata.get(
            "chunk_index",
            "Unknown",
        )

        sections.append(
            "\n".join(
                [
                    f"Result {index}",
                    f"Source invoice: {invoice_number}",
                    f"Vendor: {vendor}",
                    f"Page: {metadata.get('page', 'Unknown')}",
                    f"Document chunk: {chunk_index}",
                    f"Relevance distance: {result['distance']:.4f}",
                    f"Content: {result['document']}",
                ]
            )
        )

    return "\n\n".join(sections)
