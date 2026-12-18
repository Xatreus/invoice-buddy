from decimal import Decimal

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from invoice_buddy.anomaly_detection import compare_average, detect_large_invoice
from invoice_buddy.anomaly_repository import create_anomaly_if_missing
from invoice_buddy.db_models import InvoiceDB


def monitor_invoices(
    session: Session,
    large_invoice_threshold: Decimal = Decimal("100000.00"),
) -> dict:
    session.execute(text("SELECT pg_advisory_xact_lock(11235814)"))
    invoices = session.scalars(
        select(InvoiceDB).order_by(InvoiceDB.invoice_date, InvoiceDB.id)
    ).all()
    running = {}
    anomalies = []
    for invoice in invoices:
        key = (invoice.vendor.casefold(), invoice.currency)
        total, count = running.get(key, (Decimal(0), 0))
        running[key] = (total + invoice.total, count + 1)
        checks = [detect_large_invoice(invoice, large_invoice_threshold)]
        if count:
            checks.append(compare_average(invoice, total / count))
        for anomaly in filter(None, checks):
            stored_anomaly = create_anomaly_if_missing(
                session=session,
                invoice_id=anomaly.invoice_id,
                anomaly_type=anomaly.anomaly_type,
                severity="warning",
                message=anomaly.message,
                commit=False,
            )

            anomalies.append(
                {
                    "id": stored_anomaly.id,
                    "invoice_id": stored_anomaly.invoice_id,
                    "invoice_number": anomaly.invoice_number,
                    "vendor": anomaly.vendor,
                    "anomaly_type": stored_anomaly.anomaly_type,
                    "severity": stored_anomaly.severity,
                    "message": stored_anomaly.message,
                    "resolved": stored_anomaly.resolved,
                }
            )

    session.commit()
    return {
        "anomaly_count": len(anomalies),
        "anomalies": anomalies,
    }
