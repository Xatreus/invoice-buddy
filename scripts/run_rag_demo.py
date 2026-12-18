from pathlib import Path

from invoice_buddy.database import SessionLocal, init_db
from invoice_buddy.document_hash import calculate_file_hash
from invoice_buddy.pdf_import_service import import_invoice_from_pdf
from invoice_buddy.rag import format_search_results, search_invoice_text
from invoice_buddy.repositories import get_invoice_by_document_hash


def main():
    path = Path("data/real_invoice.pdf")
    init_db()
    with SessionLocal() as session:
        row = get_invoice_by_document_hash(session, calculate_file_hash(path))
        if row is None:
            import_invoice_from_pdf(session, path)
            row = get_invoice_by_document_hash(session, calculate_file_hash(path))
        query = input("Ask something about the sample invoice: ").strip()
        results = search_invoice_text(query, scope={"id": row.id}, session=session)
        print(format_search_results(results))


if __name__ == "__main__":
    main()
