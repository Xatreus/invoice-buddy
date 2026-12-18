import os

from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, sessionmaker

load_dotenv()
url = make_url(os.getenv("DATABASE_URL", "postgresql://invoice@localhost:5432/invoice"))
if url.get_backend_name() != "postgresql":
    raise ValueError("Invoice Buddy requires PostgreSQL with the vector extension.")
engine = create_engine(
    url.set(drivername="postgresql+psycopg"), pool_pre_ping=True, hide_parameters=True
)


class Base(DeclarativeBase):
    pass


SessionLocal = sessionmaker(bind=engine, autoflush=False)


def init_db(db_engine=engine):
    from invoice_buddy import db_models  # noqa: F401

    with db_engine.begin() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(11235813)"))
        connection.execute(
            text("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
        )
        Base.metadata.create_all(bind=connection)
