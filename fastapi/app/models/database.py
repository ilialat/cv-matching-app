from sqlalchemy import (
    Column,
    String,
    Integer,
    DateTime,
    Boolean,
    Float,
    JSON,
    Text,
    Index,
    Enum,
    ForeignKey,
)

from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.dialects.postgresql import UUID, JSONB
from datetime import datetime
import uuid

Base = declarative_base()


class ProcessBacklog(Base):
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


class CVExtraction(Base):
    __tablename__ = "cv_extractions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    checksum = Column(String(64), unique=True, nullable=False, index=True)
    
    # Foreign key to ProcessBacklog.id
    process_id = Column(UUID(as_uuid=True), ForeignKey('process_backlog.id'), nullable=True, index=True)

    # Extraction result stored as JSON
    extraction_result = Column(JSON, nullable=False)

    # Operation IDs as JSONB array
    operation_ids = Column(JSONB, nullable=False, default=list)

    # File info stored as JSONB
    file_info = Column(JSONB, nullable=False)

    created_at = Column(DateTime, default=datetime.utcnow,
                        nullable=False, index=True)
    updated_at = Column(DateTime, default=datetime.utcnow,
                        onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        Index('idx_cv_extractions_checksum', 'checksum'),
        Index('idx_cv_extractions_created_at', 'created_at'),
        Index('idx_cv_extractions_process_id', 'process_id'),
    )


class CVMatchResult(Base):
    __tablename__ = "cv_match_results"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    
    # Foreign key to ProcessBacklog.id
    process_id = Column(UUID(as_uuid=True), ForeignKey('process_backlog.id'), nullable=True, index=True)

    # Link to extracted CV via checksum
    cv_checksum = Column(String(64), nullable=False, index=True)

    # Matching outcome
    breakdown = Column(JSONB, nullable=False)
    reasoning = Column(Text, nullable=True)

    # Inputs and context
    vacancy_text = Column(Text, nullable=False)
    candidate_snapshot = Column(JSONB, nullable=False)

    # Related operation logs
    operation_ids = Column(JSONB, nullable=False, default=list)

    created_at = Column(DateTime, default=datetime.utcnow,
                        nullable=False, index=True)
    updated_at = Column(DateTime, default=datetime.utcnow,
                        onupdate=datetime.utcnow, nullable=False)

    __table_args__ = (
        Index('idx_cv_match_results_checksum', 'cv_checksum'),
        Index('idx_cv_match_results_created_at', 'created_at'),
        Index('idx_cv_match_results_process_id', 'process_id'),
    )


class OperationLog(Base):
    __tablename__ = "operation_logs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    operation_id = Column(String(255), unique=True, nullable=False, index=True)
    document_checksum = Column(String(64), nullable=False, index=True)
    timestamp = Column(DateTime, default=datetime.utcnow,
                       nullable=False, index=True)
    operation_type = Column(
        String(50), default="cv_extraction", nullable=False)

    attempt_number = Column(Integer, nullable=False)
    is_final_attempt = Column(Boolean, nullable=False)
    max_retries = Column(Integer, default=2, nullable=False)

    status = Column(String(20), nullable=False)  # success|failure|timeout
    error_message = Column(Text, nullable=True)

    # Bedrock usage stored as JSONB
    bedrock_usage = Column(JSONB, nullable=True)

    prompt_version = Column(String(50), nullable=False)

    # Fields extracted stored as JSONB
    fields_extracted = Column(JSONB, nullable=True)

    # Processing time stored as JSONB
    processing_time = Column(JSONB, nullable=True)

    # File info stored as JSONB
    file_info = Column(JSONB, nullable=False)

    estimated_cost_usd = Column(Float, nullable=True)

    cache_hit = Column(Boolean, default=False, nullable=False)

    __table_args__ = (
        Index('idx_operation_logs_operation_id', 'operation_id'),
        Index('idx_operation_logs_document_checksum', 'document_checksum'),
        Index('idx_operation_logs_timestamp', 'timestamp'),
        Index('idx_operation_logs_status_timestamp', 'status', 'timestamp'),
    )