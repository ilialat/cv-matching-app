from sqlalchemy import (
    Column,
    String,
    Integer,
    DateTime,
    Text,
    Index,
    Enum,
)

from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.dialects.postgresql import UUID, JSONB
from datetime import datetime
import uuid

Base = declarative_base()


class ProcessBacklog(Base):
    """
    Table to track files that need processing.
    This matches the structure from the main app.
    """
    __tablename__ = "process_backlog"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)

    system_name = Column(String(255), nullable=False, index=True)
    system_id = Column(Integer, nullable=False, index=True)

    # 0=extract, 1=extract+match
    process_type = Column(Integer, nullable=False, index=True)
    files = Column(JSONB, nullable=False)
    vacancy = Column(Text, nullable=True)  # Required when process_type=1

    extract_callback = Column(String(500), nullable=True)
    # Required when process_type=1
    matching_callback = Column(String(500), nullable=True)

    date = Column(DateTime, nullable=False, index=True)

    # Processing status
    status = Column(
        Enum(
            'QUEUED', 'PROCESSING', 'SUCCEEDED', 'FAILED', 'CANCELLED',
            name='process_backlog_status'
        ),
        nullable=False,
        default='QUEUED',
        index=True,
    )

    # Number of retry attempts performed by scheduler on transient failures
    retries = Column(Integer, default=0, nullable=False)

    # Link to operation logs
    operation_ids = Column(JSONB, nullable=False, default=list)

    # Standard timestamps
    created_at = Column(DateTime, default=datetime.utcnow,
                        nullable=False, index=True)
    updated_at = Column(DateTime, default=datetime.utcnow,
                        onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        Index('idx_process_backlog_system', 'system_name', 'system_id'),
        Index('idx_process_backlog_status_date', 'status', 'date'),
        Index('idx_process_backlog_type_status', 'process_type', 'status'),
    )
