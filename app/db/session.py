"""SQLAlchemy engine, declarative base, and session factory."""

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    """Base class for all business database models."""


engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    # Required behind a connection pooler such as Neon's.
    connect_args={"prepare_threshold": None},
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
)
