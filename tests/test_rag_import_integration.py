import pytest
from sqlalchemy import func, select
from test_pdf_import_service import create_invoice_pdf

from invoice_buddy.db_models import InvoiceChunk, InvoiceDB
from invoice_buddy.pdf_import_service import DuplicateInvoice, import_invoice_from_pdf


def test_import_invoice_indexes_text(db, tmp_path):
    path = tmp_path / "invoice.pdf"
    create_invoice_pdf(path)
    inv = import_invoice_from_pdf(db, path)
    assert db.scalar(select(InvoiceDB.document_hash))
    assert db.scalar(select(InvoiceChunk.content)).find(inv.invoice_number) >= 0


def test_duplicate_invoice_is_not_indexed(db, tmp_path):
    path = tmp_path / "invoice.pdf"
    create_invoice_pdf(path)
    import_invoice_from_pdf(db, path)
    with pytest.raises(DuplicateInvoice):
        import_invoice_from_pdf(db, path)
    assert db.scalar(select(func.count(InvoiceChunk.id))) == 1


def test_no_partial_invoice_on_index_error(db, tmp_path, monkeypatch):
    path = tmp_path / "invoice.pdf"
    create_invoice_pdf(path)

    def fail(*args, **kwargs):
        raise RuntimeError("Index error")

    monkeypatch.setattr("invoice_buddy.pdf_import_service.index_invoice_text", fail)
    with pytest.raises(RuntimeError):
        import_invoice_from_pdf(db, path)
    assert db.scalar(select(func.count(InvoiceDB.id))) == 0
    assert db.scalar(select(func.count(InvoiceChunk.id))) == 0
