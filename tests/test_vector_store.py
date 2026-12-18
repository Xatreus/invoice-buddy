from datetime import date

import pytest
from sqlalchemy import func, select

from invoice_buddy.db_models import InvoiceChunk, InvoiceDB
from invoice_buddy.rag import index_invoice_text, search_invoice_text
from invoice_buddy.vector_store import add_documents, search_documents


def seed(db, number="INV-001", vendor="AWS"):
    bill = InvoiceDB(
        invoice_number=number,
        vendor=vendor,
        invoice_date=date(2026, 1, 1),
        currency="USD",
        total=10,
        subtotal=10,
        tax=0,
    )
    db.add(bill)
    db.flush()
    return bill


def test_add_and_search_documents(db):
    for i, (vendor, content) in enumerate(
        [("AWS", "Cloud hosting services"), ("Office Depot", "Furniture and desks")]
    ):
        bill = seed(db, f"INV-{i}", vendor)
        index_invoice_text(bill.invoice_number, vendor, content, session=db)
    hit = search_invoice_text("cloud computing", n_results=1, session=db)[0]
    assert hit["metadata"]["vendor"] == "AWS"
    assert hit["metadata"]["page"] == 1
    assert (
        search_invoice_text("INV-1", session=db)[0]["metadata"]["vendor"]
        == "Office Depot"
    )


def test_search_empty_collection(db):
    assert search_documents([1.0] + [0.0] * 383, session=db) == []


def test_add_documents_rejects_mismatched_lengths(db):
    with pytest.raises(ValueError):
        add_documents(
            session=db,
            invoice_id=1,
            documents=["one", "two"],
            embeddings=[[1.0]],
            pages=[1, 2],
        )


def test_search_rejects_invalid_result_count(db):
    with pytest.raises(ValueError):
        search_documents([1.0], n_results=0, session=db)


def test_replacement_and_cascading_delete(db):
    bill = seed(db)
    index_invoice_text(
        "INV-001", "AWS", "hosting " * 500 + "\fTerms net 30", session=db
    )
    assert db.scalar(select(func.count(InvoiceChunk.id))) >= 4
    assert search_invoice_text("net 30", session=db)[0]["metadata"]["page"] == 2
    index_invoice_text("INV-001", "AWS", "New terms", session=db)
    assert db.scalar(select(func.count(InvoiceChunk.id))) == 1
    db.delete(bill)
    db.flush()
    assert db.scalar(select(func.count(InvoiceChunk.id))) == 0
