"""Transactional pgvector storage and reciprocal-rank fusion of dense and lexical hits."""

import re
from collections import Counter
from contextlib import nullcontext

from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from invoice_buddy.database import SessionLocal
from invoice_buddy.db_models import InvoiceChunk as Chunk
from invoice_buddy.db_models import InvoiceDB as Invoice


def add_documents(
    *,
    session: Session,
    invoice_id: int,
    documents: list[str],
    embeddings: list[list[float]],
    pages: list[int],
) -> None:
    if not len(documents) == len(embeddings) == len(pages):
        raise ValueError("Documents, embeddings and pages must have the same length.")
    if not documents:
        return
    # Serialize concurrent re-indexing and remove stale trailing chunks.
    session.execute(
        select(Invoice.id).where(Invoice.id == invoice_id).with_for_update()
    ).scalar_one()
    session.execute(delete(Chunk).where(Chunk.invoice_id == invoice_id))
    session.execute(
        insert(Chunk),
        [
            {
                "invoice_id": invoice_id,
                "content": doc,
                "embedding": embedding,
                "page": page,
                "chunk_index": i,
            }
            for i, (doc, embedding, page) in enumerate(
                zip(documents, embeddings, pages, strict=True)
            )
        ],
    )


def search_documents(
    query_embedding, n_results=5, where=None, *, query="", session=None
):
    if not 1 <= n_results <= 50:
        raise ValueError("n_results must be between 1 and 50.")
    # Exact invoice and scope filters are applied before ranking. For small filtered
    # subsets force an exact distance sort instead of filtering approximate neighbors.
    filters = []
    for key, value in (where or {}).items():
        if key == "year":
            filters.append(func.extract("year", Invoice.invoice_date) == value)
        elif key in {"invoice_number", "currency", "vendor", "id"}:
            filters.append(getattr(Invoice, key) == value)
        else:
            raise ValueError("Unsupported retrieval filter.")

    with nullcontext(session) if session is not None else SessionLocal() as db:
        distance = Chunk.embedding.cosine_distance(query_embedding)
        base = (
            select(
                Chunk.id,
                Chunk.invoice_id,
                Chunk.chunk_index,
                Chunk.page,
                Chunk.content,
                Invoice.invoice_number,
                Invoice.vendor,
                distance.label("distance"),
            )
            .join(Invoice, Invoice.id == Chunk.invoice_id)
            .where(*filters)
        )
        depth = max(40, n_results * 5)
        dense = db.execute(
            base.order_by(distance + 0 if filters else distance).limit(depth)
        ).all()
        terms = re.findall(r"\w+", query.lower())[:64]
        keywords = func.websearch_to_tsquery("english", " OR ".join(terms))
        lexical = (
            db.execute(
                base.where(Chunk.keywords.op("@@")(keywords))
                .order_by(func.ts_rank_cd(Chunk.keywords, keywords).desc(), distance)
                .limit(depth)
            ).all()
            if terms
            else []
        )
        # A rare invoice identifier can otherwise be crowded out by boilerplate.
        exact = []
        identifiers = re.findall(r"[\w]+(?:[-./][\w]+)*", query.lower().rstrip("."))
        identifiers = [
            s for s in identifiers if len(s) >= 3 and any(c.isdigit() for c in s)
        ]
        if identifiers:
            exact = db.execute(
                base.where(func.lower(Invoice.invoice_number).in_(identifiers))
                .order_by(distance)
                .limit(depth)
            ).all()
        scores = Counter()
        rows = {}
        for candidates, weight in ((dense, 1), (lexical, 1), (exact, 3)):
            for rank, row in enumerate(candidates, 1):
                scores[row.id] += weight / (60 + rank)
                rows[row.id] = row

        results = []
        per_invoice = Counter()
        exact_ids = {row.id for row in exact}
        keyword_ids = {row.id for row in lexical}
        for key, _ in scores.most_common():
            row = rows[key]
            if exact_ids and key not in exact_ids:
                continue
            if not exact_ids and key not in keyword_ids and row.distance > 0.78:
                continue
            if (
                not exact_ids
                and not (where or {}).get("invoice_number")
                and per_invoice[row.invoice_id] >= 2
            ):
                continue
            per_invoice[row.invoice_id] += 1
            results.append(
                {
                    "id": row.id,
                    "document": row.content,
                    "distance": float(row.distance),
                    "metadata": {
                        "invoice_id": row.invoice_id,
                        "invoice_number": row.invoice_number,
                        "vendor": row.vendor,
                        "chunk_index": row.chunk_index,
                        "page": row.page,
                    },
                }
            )
            if len(results) == n_results:
                break
        return results
