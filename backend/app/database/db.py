"""Database engine, WAL/foreign_keys setup, and session factory (Owner: Member 2)."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    """SQLAlchemy 2 declarative base for NotebookGuard ORM models."""


def _is_sqlite(url: str) -> bool:
    return url.startswith("sqlite")


def _is_sqlite_memory(url: str) -> bool:
    return url in {"sqlite://", "sqlite:///:memory:"} or ":memory:" in url


def _ensure_sqlite_parent_dir(url: str) -> None:
    if url.startswith("sqlite:///") and not _is_sqlite_memory(url):
        path_str = url[len("sqlite:///") :]
        db_path = Path(path_str)
        db_path.parent.mkdir(parents=True, exist_ok=True)


def create_db_engine(database_url: str) -> Engine:
    """Create a SQLAlchemy engine configured for SQLite WAL + foreign_keys=ON."""
    _ensure_sqlite_parent_dir(database_url)

    kwargs: dict = {"future": True}
    if _is_sqlite(database_url):
        connect_args = {"check_same_thread": False, "timeout": 5.0}
        kwargs["connect_args"] = connect_args
        if _is_sqlite_memory(database_url):
            kwargs["poolclass"] = StaticPool

    engine = create_engine(database_url, **kwargs)

    if _is_sqlite(database_url):
        is_mem = _is_sqlite_memory(database_url)

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys = ON")
            cursor.execute("PRAGMA busy_timeout = 5000")
            if not is_mem:
                cursor.execute("PRAGMA journal_mode = WAL")
            cursor.close()

    return engine


class Database:
    """Owns SQLAlchemy Engine and SessionLocal factory."""

    def __init__(self, database_url: str) -> None:
        self.database_url = database_url
        self.engine = create_db_engine(database_url)
        self.SessionLocal = sessionmaker(
            bind=self.engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )

    def init_db(self) -> None:
        """Create all tables and indexes if they do not exist."""
        # Import models so metadata is populated before create_all
        from app.database import models  # noqa: F401

        Base.metadata.create_all(bind=self.engine)

    @contextmanager
    def session(self) -> Iterator[Session]:
        """Provide a transactional session that rolls back on error and always closes."""
        sess = self.SessionLocal()
        try:
            yield sess
            sess.commit()
        except Exception:
            sess.rollback()
            raise
        finally:
            sess.close()

    def check_connection(self) -> bool:
        with self.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
