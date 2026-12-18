"""Async engine and sessions (SQLAlchemy 2 + psycopg 3).

db = Database(settings.database_url)
async with db.session() as session:          # commits on success, rolls back on error
    session.add(...)
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from studio_core.db.models import ALL_TABLES


class Database:
    def __init__(self, url: str, *, pool_size: int = 10, echo: bool = False) -> None:
        self.engine: AsyncEngine = create_async_engine(
            url, pool_size=pool_size, max_overflow=pool_size, pool_pre_ping=True, echo=echo
        )
        self.sessionmaker = async_sessionmaker(self.engine, expire_on_commit=False)

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        """A unit of work: commit on success, roll back on exception."""
        async with self.sessionmaker() as session:
            try:
                yield session
                await session.commit()
            except BaseException:
                await session.rollback()
                raise

    async def ping(self) -> bool:
        async with self.engine.connect() as conn:
            await conn.execute(text("select 1"))
        return True

    async def truncate_all(self) -> None:
        """Delete every row of every studio table. Tests only."""
        tables = ", ".join(ALL_TABLES)
        async with self.engine.begin() as conn:
            await conn.execute(text(f"truncate {tables} restart identity cascade"))

    async def dispose(self) -> None:
        await self.engine.dispose()
