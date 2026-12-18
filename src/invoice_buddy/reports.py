"""Authoritative dashboard and model evidence, computed over the same filtered set."""

from datetime import date
from decimal import Decimal

from sqlalchemy import func, or_, select

from invoice_buddy.db_models import InvoiceDB as Bill
from invoice_buddy.db_models import LineItemDB
from invoice_buddy.services import round_money


def filters(
    *, currency=None, year=None, vendor=None, start_date=None, end_date=None, q=None
):
    clauses = []
    if year:
        clauses.extend(
            [
                Bill.invoice_date >= date(year, 1, 1),
                Bill.invoice_date <= date(year, 12, 31),
            ]
        )
    if currency:
        clauses.append(Bill.currency == currency)
    if vendor:
        clauses.append(Bill.vendor == vendor)
    if start_date:
        clauses.append(Bill.invoice_date >= start_date)
    if end_date:
        clauses.append(Bill.invoice_date <= end_date)
    if q:
        clauses.append(
            or_(
                Bill.invoice_number.icontains(q, autoescape=True),
                Bill.vendor.icontains(q, autoescape=True),
            )
        )
    return clauses


def record(bill: Bill):
    return {
        key: getattr(bill, key)
        for key in (
            "id",
            "invoice_number",
            "vendor",
            "currency",
            "invoice_date",
            "due_date",
            "total",
            "subtotal",
            "tax",
        )
    }


def next_month(period: str):
    year, month = map(int, period.split("-"))
    return f"{year + (month == 12):04d}-{month % 12 + 1:02d}"


def forecast(months):
    if not months:
        return None
    window = [months[-1]]
    for previous in months[-3:-1][::-1]:
        if next_month(previous["period"]) != window[0]["period"]:
            break
        window.insert(0, previous)
    if len(window) < 2:
        return None
    estimate = round_money(sum(row["total"] for row in window) / len(window))
    return {
        "period": next_month(window[-1]["period"]),
        "estimate": estimate,
        "change": estimate - window[-1]["total"],
        "observations": len(window),
        "method": "Trailing mean of consecutive recorded months",
    }


def report(db, **scope):
    clauses = filters(**scope)
    month = func.to_char(Bill.invoice_date, "YYYY-MM")
    totals = func.sum(Bill.total)
    rows = db.execute(
        select(Bill.currency, month, totals, func.count(), func.sum(Bill.tax))
        .where(*clauses)
        .group_by(Bill.currency, month)
        .order_by(Bill.currency, month)
    )
    groups = {}
    for code, period, amount, count, tax in rows:
        group = groups.setdefault(
            code,
            {
                "currency": code,
                "count": 0,
                "total": Decimal("0.00"),
                "tax": Decimal("0.00"),
                "monthly": [],
                "yearly": {},
                "vendors": [],
            },
        )
        group["count"] += count
        group["total"] += amount
        group["tax"] += tax
        group["monthly"].append({"period": period, "count": count, "total": amount})
        year = period[:4]
        group["yearly"][year] = group["yearly"].get(year, 0) + amount
    for code, group in groups.items():
        group["average"] = round_money(group["total"] / group["count"])
        group["forecast"] = forecast(group["monthly"])
        match = [*clauses, Bill.currency == code]
        maximum = db.scalar(
            select(Bill).where(*match).order_by(Bill.total.desc(), Bill.id).limit(1)
        )
        group["largest"] = record(maximum)
        vendors = db.execute(
            select(Bill.vendor, totals, func.count())
            .where(*match)
            .group_by(Bill.vendor)
            .order_by(totals.desc(), Bill.vendor)
        )
        group["vendors"] = [
            {"name": name, "total": amount, "count": n} for name, amount, n in vendors
        ]
    return list(groups.values())


def compact_report(db, **scope):
    groups = report(db, **scope)
    for group in groups:
        group["vendor_count"] = len(group["vendors"])
        group["top_vendors"] = group.pop("vendors")[:8]
        group["recent_months"] = group.pop("monthly")[-12:]
    return groups


def item_spend(db, description: str, **scope):
    """Total matching line items themselves, excluding tax and unrelated items."""
    stmt = (
        select(
            Bill.currency,
            func.count(func.distinct(Bill.id)),
            func.sum(LineItemDB.amount),
        )
        .join(LineItemDB, LineItemDB.invoice_id == Bill.id)
        .where(
            *filters(**scope),
            LineItemDB.description.icontains(description, autoescape=True),
        )
        .group_by(Bill.currency)
        .order_by(Bill.currency)
    )
    return [
        {"currency": code, "invoice_count": count, "item_subtotal": amount}
        for code, count, amount in db.execute(stmt)
    ]
