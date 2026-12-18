from decimal import InvalidOperation
from pathlib import Path

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from invoice_buddy.document_hash import calculate_file_hash
from invoice_buddy.duplicate_detection import find_duplicate_invoice
from invoice_buddy.llm_extraction import extract_invoice_with_llm
from invoice_buddy.mappers import invoice_to_db
from invoice_buddy.models import Invoice
from invoice_buddy.pdf_extraction import extract_invoice_from_text
from invoice_buddy.pdf_ingestion import extract_text_from_pdf
from invoice_buddy.rag import index_invoice_text
from invoice_buddy.repositories import get_invoice_by_document_hash


class DuplicateInvoice(ValueError):
    pass


def import_invoice_from_pdf(session: Session, file_path: str | Path) -> Invoice:
    digest = calculate_file_hash(file_path)
    # Do not hold a connection while parsing or waiting on inference.
    with Session(session.get_bind()) as lookup:
        if get_invoice_by_document_hash(lookup, digest) is not None:
            raise DuplicateInvoice("This PDF already exists.")
    text = extract_text_from_pdf(file_path)
    if not text.strip():
        raise ValueError("No selectable text found. Run OCR on this PDF first.")
    try:
        invoice = extract_invoice_from_text(text.replace("\f", "\n"))
    except ValueError, InvalidOperation:
        invoice = extract_invoice_with_llm(text)
    try:
        if (
            find_duplicate_invoice(session, invoice.invoice_number, invoice.vendor)
            is not None
        ):
            raise DuplicateInvoice(f"Invoice {invoice.invoice_number} already exists.")
        row = invoice_to_db(invoice)
        row.document_hash = digest
        session.add(row)
        session.flush()
        index_invoice_text(
            invoice.invoice_number, invoice.vendor, text, session=session
        )
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        if getattr(exc.orig, "sqlstate", None) == "23505":
            raise DuplicateInvoice("This invoice already exists.") from exc
        raise
    except Exception:
        session.rollback()
        raise
    return invoice
