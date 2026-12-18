from sqlalchemy import func, select
from sqlalchemy.orm import Session

from invoice_buddy.db_models import InvoiceDB


def find_duplicate_invoice(
    session: Session,
    invoice_number: str,
    vendor: str | None = None,
) -> InvoiceDB | None:
    statement = select(InvoiceDB).where(
        func.lower(InvoiceDB.invoice_number) == invoice_number.lower()
    )
    if vendor is not None:
        statement = statement.where(func.lower(InvoiceDB.vendor) == vendor.lower())

    return session.scalar(statement)
