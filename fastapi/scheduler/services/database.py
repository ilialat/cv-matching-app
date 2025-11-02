from sqlalchemy import create_engine, select, func, and_
from sqlalchemy.ext.asyncio import (
    create_async_engine,
    async_sessionmaker,
    AsyncSession
)
from sqlalchemy.orm import sessionmaker, Session
from typing import Optional, List
import logging

from core.config import settings
from models.database import Base, ProcessBacklog

logger = logging.getLogger(__name__)


class DatabaseService:
    def __init__(self):
        # Create both sync and async engines
        self.engine = create_engine(
            settings.database_url,
            pool_size=10,
            max_overflow=20,
            pool_pre_ping=True,
            pool_recycle=3600
        )

        # Convert postgres:// to postgresql+asyncpg:// for async
        async_url = settings.database_url.replace(
            "postgresql://", "postgresql+asyncpg://")
        self.async_engine = create_async_engine(
            async_url,
            pool_size=10,
            max_overflow=20,
            pool_pre_ping=True,
            pool_recycle=3600
        )

        self.SessionLocal = sessionmaker(
            autocommit=False, autoflush=False, bind=self.engine
        )
        self.AsyncSessionLocal = async_sessionmaker(
            bind=self.async_engine,
            class_=AsyncSession,
            expire_on_commit=False
        )
        self._create_tables()

    def _create_tables(self):
        """Create database tables if they don't exist."""
        try:
            Base.metadata.create_all(bind=self.engine)
            logger.info("Database tables created successfully")
        except Exception as e:
            logger.error(f"Error creating database tables: {e}")

    def get_session(self) -> Session:
        """Get a database session."""
        return self.SessionLocal()

    def close(self):
        """Close database connections."""
        try:
            self.engine.dispose()
            logger.info("Database connections closed")
        except Exception as e:
            logger.error(f"Error closing database connections: {e}")

    def get_pending_files_count(self) -> int:
        """Get count of pending files to process."""
        with self.get_session() as session:
            try:
                result = session.execute(
                    select(func.count(ProcessBacklog.id))
                    .where(ProcessBacklog.status == "QUEUED")
                )
                return result.scalar() or 0
            except Exception as e:
                logger.error(f"Error getting pending files count: {e}")
                return 0

    def get_pending_files(
        self, limit: Optional[int] = None
    ) -> List[ProcessBacklog]:
        """Get pending files for processing."""
        with self.get_session() as session:
            try:
                query = (
                    select(ProcessBacklog)
                    .where(
                        and_(
                            ProcessBacklog.status == "QUEUED",
                            ProcessBacklog.retries < (
                                settings.scheduler_max_retries_per_file
                            )
                        )
                    )
                    .order_by(
                        ProcessBacklog.date.asc()
                    )
                )

                if limit:
                    query = query.limit(limit)

                result = session.execute(query)
                return list(result.scalars().all())
            except Exception as e:
                logger.error(f"Error getting pending files: {e}")
                return []

    async def update_file_status(self, file_id: int, status: str):
        async with self.AsyncSessionLocal() as session:
            try:
                result = await session.execute(
                    select(ProcessBacklog).where(ProcessBacklog.id == file_id)
                )
                file_record = result.scalar_one_or_none()
                if file_record:
                    file_record.status = status
                    await session.commit()
                    logger.debug(f"Updated file {file_id} status to {status}")
                else:
                    logger.warning(f"File {file_id} not found in database")
            except Exception as e:
                logger.error(f"Error updating file status: {e}")
                await session.rollback()

    async def increment_retries(self, file_id: int):
        """Increment retry count for a ProcessBacklog item"""
        async with self.AsyncSessionLocal() as session:
            try:
                result = await session.execute(
                    select(ProcessBacklog).where(ProcessBacklog.id == file_id)
                )
                file_record = result.scalar_one_or_none()
                if file_record:
                    current_retries = getattr(file_record, 'retries', 0) or 0
                    file_record.retries = current_retries + 1
                    await session.commit()
                    logger.debug(
                        f"Incremented retries for file {file_id} "
                        f"to {file_record.retries}"
                    )
                else:
                    logger.warning(f"File {file_id} not found in database")
            except Exception as e:
                logger.error(f"Error incrementing retries: {e}")
                await session.rollback()


# Global database instance
database = DatabaseService()
