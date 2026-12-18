"""Never run against the application database. Each test run owns one random schema."""

import os
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url

test_url = make_url(
    os.environ.get("TEST_DATABASE_URL", "postgresql://invoice@localhost/invoice_test")
)
if not test_url.database.endswith("_test"):
    raise RuntimeError("Use a dedicated TEST_DATABASE_URL ending in _test.")
schema = "test_" + uuid4().hex
os.environ["DATABASE_URL"] = test_url.update_query_dict(
    {"options": f"-csearch_path={schema},public"}
).render_as_string(hide_password=False)
os.environ.update(
    INVOICE_BUDDY_API_KEY="test-workspace",
    OPENROUTER_API_KEY="test-key",
    CHAT_PROVIDERS="openrouter",
    EXTRACTION_PROVIDERS="openrouter",
    OPENROUTER_MODEL="openrouter/free",
)

from invoice_buddy import db_models  # noqa: F401
from invoice_buddy.database import Base, SessionLocal, engine
from invoice_buddy.providers import _client


@pytest.fixture(scope="session", autouse=True)
def test_schema():
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public"))
        conn.execute(text(f"CREATE SCHEMA {schema}"))
        Base.metadata.create_all(conn, checkfirst=False)
    yield
    with engine.begin() as conn:
        conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))


@pytest.fixture(autouse=True)
def isolate(test_schema):
    _client.cache_clear()
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {schema}.invoices RESTART IDENTITY CASCADE"))


@pytest.fixture
def db():
    with SessionLocal() as session:
        yield session
