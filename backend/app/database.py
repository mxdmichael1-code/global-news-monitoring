"""Async SQLAlchemy engine, schema initialization, and session helpers.

这里只负责数据库连接生命周期，不包含业务逻辑。
"""

from typing import AsyncIterator, Tuple

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.models import Base


def create_database(database_url: str) -> Tuple[AsyncEngine, async_sessionmaker[AsyncSession]]:
    """Create an async engine and its reusable session factory.

    SQLite 需要专用的线程参数；其他数据库保持默认驱动行为。
    """

    connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
    engine = create_async_engine(database_url, pool_pre_ping=True, connect_args=connect_args)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    return engine, session_factory


async def initialize_database(engine: AsyncEngine) -> None:
    """Create any tables that are absent; existing tables are left intact."""

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)


async def session_dependency(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[AsyncSession]:
    """Yield one request-scoped session and always close it afterward."""

    async with session_factory() as session:
        yield session
