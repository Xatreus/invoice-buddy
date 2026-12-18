from datetime import date
from decimal import Decimal

from invoice_buddy.agent import execute_tool
from invoice_buddy.database import SessionLocal as session_factory
from invoice_buddy.db_models import InvoiceDB


def test_execute_invoice_count_tool():
    session = session_factory()

    invoice = InvoiceDB(
        invoice_number="AGENT-001",
        vendor="ACME Supplies",
        invoice_date=date(2026, 9, 22),
        due_date=date(2026, 10, 22),
        currency="INR",
        subtotal=Decimal("10000.00"),
        tax=Decimal("1800.00"),
        total=Decimal("11800.00"),
    )

    session.add(invoice)
    session.commit()

    result = execute_tool(
        session,
        "invoice_count",
        {},
    )

    assert result == 1

    session.close()
