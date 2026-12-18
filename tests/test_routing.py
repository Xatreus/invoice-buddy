from datetime import date
from decimal import Decimal

import pytest

from invoice_buddy.agent import _call_tool
from invoice_buddy.db_models import InvoiceDB, LineItemDB
from invoice_buddy.llm_extraction import verify_source
from invoice_buddy.models import Invoice
from invoice_buddy.providers import (
    InvalidOutput,
    ProviderError,
    configured_routes,
    route,
)


def test_explicit_allowlist(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "fake-groq")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "test-123")
    monkeypatch.setenv("CLOUDFLARE_API_KEY", "fake-cloudflare")
    monkeypatch.setenv("GEMINI_API_KEY", "fake-gemini")
    monkeypatch.setenv(
        "CHAT_PROVIDERS", "groq,cloudflare,ollama,lmstudio,gemini,openrouter,groq"
    )
    configs = configured_routes("CHAT")
    assert [p.name for p in configs] == [
        "groq",
        "cloudflare",
        "ollama",
        "lmstudio",
        "gemini",
        "openrouter",
    ]
    assert "test-123/ai/v1" in configs[1].url
    assert "fake-" not in repr(configs)
    assert [p.name for p in configured_routes("EXTRACTION")] == ["openrouter"]


def test_skip_missing_keys_and_fail_closed(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY")
    monkeypatch.setenv("CHAT_PROVIDERS", "openrouter,ollama")
    assert route("CHAT", lambda p: p.name) == "ollama"
    monkeypatch.setenv("CHAT_PROVIDERS", "openrouter")
    with pytest.raises(ProviderError, match="No provider configured"):
        route("CHAT", lambda p: p.name)


def test_reject_unsubstantiated_extraction():
    invoice = Invoice(
        invoice_number="ABC-001",
        vendor="A",
        invoice_date="2026-01-01",
        currency="USD",
        total="1200.00",
        tax="0",
        subtotal="1200",
        line_items=[],
    )
    assert verify_source(invoice, "ABC-001\nTotal 1,200.00") == invoice
    with pytest.raises(InvalidOutput):
        verify_source(invoice, "ABC-001\nTotal 15.00")
    with pytest.raises(InvalidOutput):
        verify_source(invoice, "ABC-002\nTotal 1200.00")


def test_line_item_totals_and_filters(db):
    for i, code in enumerate(["USD", "USD", "GBP"]):
        row = InvoiceDB(
            invoice_number=f"A-{i}",
            vendor="Paper Co",
            currency=code,
            invoice_date=date(2026, i + 1, 1),
            total=12,
            subtotal=10,
            tax=2,
        )
        row.line_items = [
            LineItemDB(description="Green paper", quantity=1, unit_price=10, amount=10)
        ]
        db.add(row)
    db.flush()
    scope = {"currency": "USD", "year": 2026}
    result = _call_tool(db, "item_spend", {"description": "paper"}, scope, {})
    assert result == [
        {"invoice_count": 2, "currency": "USD", "item_subtotal": Decimal("20.00")}
    ]
    assert (
        _call_tool(db, "spending_report", {"start_date": "2026-02-01"}, scope, {})[0][
            "total"
        ]
        == 12
    )
    with pytest.raises(ValueError):
        _call_tool(db, "spending_report", {"currency": "GBP"}, scope, {})
    with pytest.raises(ValueError):
        _call_tool(db, "monitor_invoices", {}, scope, {})
