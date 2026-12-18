from datetime import date
from decimal import Decimal

from invoice_buddy.database import SessionLocal as session_factory
from invoice_buddy.db_models import InvoiceDB
from invoice_buddy.monitoring import monitor_invoices


def test_monitor_invoices_detects_large_invoice():
    session = session_factory()

    invoice = InvoiceDB(
        invoice_number="MONITOR-001",
        vendor="ACME Supplies",
        invoice_date=date(2026, 9, 23),
        due_date=date(2026, 10, 23),
        currency="INR",
        subtotal=Decimal("150000.00"),
        tax=Decimal("0.00"),
        total=Decimal("150000.00"),
    )

    session.add(invoice)
    session.commit()

    result = monitor_invoices(
        session,
        large_invoice_threshold=Decimal("100000.00"),
    )

    assert result["anomaly_count"] == 1
    assert result["anomalies"][0]["invoice_number"] == "MONITOR-001"
    assert result["anomalies"][0]["anomaly_type"] == "large_invoice"

    session.close()
