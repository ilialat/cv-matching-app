from sqlalchemy import create_engine, select, func, and_, Float, Integer
from sqlalchemy.orm import sessionmaker, Session
from typing import Optional, List
from datetime import datetime
import logging

from core.config import settings
from models.database import (
    Base,
    CVExtraction,
    OperationLog as OperationLogModel,
    ProcessBacklog,
    CVMatchResult,
)
from models.extraction import (
    CVExtractionDocument,
    CVExtractionResult,
    FileInfo,
)

from models.logging import OperationLog

logger = logging.getLogger(__name__)


class DatabaseService:
    def __init__(self):
        self.engine = create_engine(
            settings.database_url,
            pool_size=20,
            max_overflow=30,
            pool_pre_ping=True,
            pool_recycle=3600
        )
        self.SessionLocal = sessionmaker(
            autocommit=False, autoflush=False, bind=self.engine)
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

    async def get_cached_extraction(
        self, checksum: str
    ) -> Optional[CVExtractionDocument]:
        """Get cached extraction result by file checksum."""
        try:
            with self.get_session() as session:
                result = session.execute(
                    select(CVExtraction).where(
                        CVExtraction.checksum == checksum)
                ).scalar_one_or_none()

                if result:
                    return CVExtractionDocument(
                        checksum=result.checksum,
                        extraction_result=CVExtractionResult(
                            **result.extraction_result),
                        operation_ids=result.operation_ids,
                        file_info=FileInfo(**result.file_info),
                        created_at=result.created_at,
                        updated_at=result.updated_at
                    )
                return None
        except Exception as e:
            logger.error(f"Error retrieving cached extraction: {e}")
            return None

    async def save_extraction_result(
        self,
        checksum: str,
        extraction_result: CVExtractionResult,
        operation_ids: List[str],
        file_info: FileInfo,
        process_id: Optional[str] = None
    ) -> bool:
        """Save extraction result to database."""
        try:
            with self.get_session() as session:
                now = datetime.utcnow()

                # Check if record exists
                existing = session.execute(
                    select(CVExtraction).where(
                        CVExtraction.checksum == checksum)
                ).scalar_one_or_none()

                if existing:
                    # Update existing record
                    existing.extraction_result = extraction_result.dict()
                    existing.operation_ids = operation_ids
                    existing.file_info = file_info.dict()
                    existing.updated_at = now
                    # Update process_id if provided
                    if process_id:
                        existing.process_id = process_id
                else:
                    # Create new record
                    new_extraction = CVExtraction(
                        checksum=checksum,
                        extraction_result=extraction_result.dict(),
                        operation_ids=operation_ids,
                        file_info=file_info.dict(),
                        process_id=process_id,
                        created_at=now,
                        updated_at=now
                    )
                    session.add(new_extraction)

                session.commit()
                logger.info(
                    f"Saved extraction result for checksum: {checksum}")
                return True
        except Exception as e:
            logger.error(f"Error saving extraction result: {e}")
            return False

    async def log_operation(self, operation_log: OperationLog) -> bool:
        """Log operation details."""
        try:
            with self.get_session() as session:
                log_record = OperationLogModel(
                    operation_id=operation_log.operation_id,
                    document_checksum=operation_log.document_checksum,
                    timestamp=operation_log.timestamp,
                    operation_type=operation_log.operation_type,
                    attempt_number=operation_log.attempt_number,
                    is_final_attempt=operation_log.is_final_attempt,
                    max_retries=operation_log.max_retries,
                    status=operation_log.status,
                    error_message=operation_log.error_message,
                    bedrock_usage=operation_log.bedrock_usage.dict(
                    ) if operation_log.bedrock_usage else None,
                    prompt_version=operation_log.prompt_version,
                    fields_extracted=operation_log.fields_extracted.dict(
                    ) if operation_log.fields_extracted else None,
                    processing_time=operation_log.processing_time.dict(
                    ) if operation_log.processing_time else None,
                    file_info=operation_log.file_info,
                    estimated_cost_usd=operation_log.estimated_cost_usd,
                    cache_hit=operation_log.cache_hit,
                )

                session.add(log_record)
                session.commit()
                logger.info(f"Logged operation: {operation_log.operation_id}")
                return True
        except Exception as e:
            logger.error(f"Error logging operation: {e}")
            return False

    async def get_operation_logs(self, checksum: str) -> List[OperationLog]:
        """Get all operation logs for a document checksum."""
        try:
            with self.get_session() as session:
                results = session.execute(
                    select(OperationLogModel).where(
                        OperationLogModel.document_checksum == checksum)
                ).scalars().all()

                operation_logs = []
                for result in results:
                    # Convert back to Pydantic model
                    log_dict = {
                        'operation_id': result.operation_id,
                        'document_checksum': result.document_checksum,
                        'timestamp': result.timestamp,
                        'operation_type': result.operation_type,
                        'attempt_number': result.attempt_number,
                        'is_final_attempt': result.is_final_attempt,
                        'max_retries': result.max_retries,
                        'status': result.status,
                        'error_message': result.error_message,
                        'bedrock_usage': result.bedrock_usage,
                        'prompt_version': result.prompt_version,
                        'fields_extracted': result.fields_extracted,
                        'processing_time': result.processing_time,
                        'file_info': result.file_info,
                        'estimated_cost_usd': result.estimated_cost_usd,
                        'cache_hit': result.cache_hit,
                    }
                    operation_logs.append(OperationLog(**log_dict))

                return operation_logs
        except Exception as e:
            logger.error(f"Error retrieving operation logs: {e}")
            return []

    async def get_extraction_stats(self) -> dict:
        """Get extraction and matching statistics."""
        try:
            with self.get_session() as session:
                # Count total extractions
                total_extractions = session.scalar(
                    select(func.count(CVExtraction.id)))

                # Count total operations
                total_operations = session.scalar(
                    select(func.count(OperationLogModel.id)))

                # Count operations by type
                extraction_operations = session.scalar(
                    select(func.count(OperationLogModel.id)).where(
                        OperationLogModel.operation_type == "cv_extraction")
                )

                matching_operations = session.scalar(
                    select(func.count(OperationLogModel.id)).where(
                        OperationLogModel.operation_type == "cv_matching")
                )

                # Count successful operations
                successful_operations = session.scalar(
                    select(func.count(OperationLogModel.id)).where(
                        OperationLogModel.status == "success")
                )

                successful_extractions = session.scalar(
                    select(func.count(OperationLogModel.id)).where(
                        and_(
                            OperationLogModel.status == "success",
                            OperationLogModel.operation_type
                            == "cv_extraction",
                        )
                    )
                )

                successful_matchings = session.scalar(
                    select(func.count(OperationLogModel.id)).where(
                        and_(
                            OperationLogModel.status == "success",
                            OperationLogModel.operation_type == "cv_matching",
                        )
                    )
                )

                # Count failed operations
                failed_operations = session.scalar(
                    select(func.count(OperationLogModel.id)).where(
                        OperationLogModel.status == "failure")
                )

                # Calculate aggregated statistics
                stats_query = session.execute(
                    select(
                        func.avg(
                            func.cast(
                                OperationLogModel.fields_extracted[
                                    'field_completion_rate'
                                ],
                                Float,
                            )
                        ).label('avg_completion_rate'),
                        func.sum(
                            func.cast(
                                OperationLogModel.bedrock_usage[
                                    'total_tokens'
                                ],
                                Integer,
                            )
                        ).label('total_tokens'),
                        func.sum(OperationLogModel.estimated_cost_usd).label(
                            'total_cost'
                        ),
                    ).where(OperationLogModel.fields_extracted.isnot(None))
                ).first()

                extraction_tokens_query = session.execute(
                    select(
                        func.sum(
                            func.cast(
                                OperationLogModel.bedrock_usage[
                                    'total_tokens'
                                ],
                                Integer,
                            )
                        ).label('extraction_tokens')
                    ).where(
                        and_(
                            OperationLogModel.operation_type
                            == "cv_extraction",
                            OperationLogModel.bedrock_usage.isnot(None),
                        )
                    )
                ).first()

                matching_tokens_query = session.execute(
                    select(
                        func.sum(
                            func.cast(
                                OperationLogModel.bedrock_usage[
                                    'total_tokens'
                                ],
                                Integer,
                            )
                        ).label('matching_tokens')
                    ).where(
                        and_(
                            OperationLogModel.operation_type == "cv_matching",
                            OperationLogModel.bedrock_usage.isnot(None),
                        )
                    )
                ).first()

                avg_completion_rate = stats_query.avg_completion_rate or 0
                total_tokens = stats_query.total_tokens or 0
                total_cost = stats_query.total_cost or 0
                extraction_tokens = (
                    extraction_tokens_query.extraction_tokens or 0
                )
                matching_tokens = matching_tokens_query.matching_tokens or 0

                return {
                    "total_extractions": total_extractions or 0,
                    "total_operations": total_operations or 0,
                    "extraction_operations": extraction_operations or 0,
                    "matching_operations": matching_operations or 0,
                    "successful_operations": successful_operations or 0,
                    "successful_extractions": successful_extractions or 0,
                    "successful_matchings": successful_matchings or 0,
                    "failed_operations": failed_operations or 0,
                    "success_rate": (
                        successful_operations / total_operations
                    ) if total_operations > 0 else 0,
                    "extraction_success_rate": (
                        successful_extractions / extraction_operations
                    ) if extraction_operations > 0 else 0,
                    "matching_success_rate": (
                        successful_matchings / matching_operations
                    ) if matching_operations > 0 else 0,
                    "average_field_completion_rate": float(
                        avg_completion_rate
                    ),

                    "total_tokens_used": int(total_tokens),
                    "extraction_tokens_used": int(extraction_tokens),
                    "matching_tokens_used": int(matching_tokens),
                    "total_estimated_cost_usd": float(total_cost)
                }
        except Exception as e:
            logger.error(f"Error getting extraction stats: {e}")
            return {}

    async def create_process_backlog_item(
        self,
        system_name: str,
        system_id: int,
        process_type: int,
        files: str,
        date: datetime,
        vacancy: Optional[str] = None,
        extract_callback: Optional[str] = None,
        matching_callback: Optional[str] = None
    ) -> Optional[str]:
        """Create new process backlog item, returns the UUID as string."""
        try:
            with self.get_session() as session:
                now = datetime.utcnow()

                new_process = ProcessBacklog(
                    system_name=system_name,
                    system_id=system_id,
                    process_type=process_type,
                    files=files,
                    vacancy=vacancy,
                    extract_callback=extract_callback,
                    matching_callback=matching_callback,
                    date=date,
                    status='QUEUED',
                    retries=0,
                    operation_ids=[],
                    created_at=now,
                    updated_at=now
                )

                session.add(new_process)
                session.commit()
                session.refresh(new_process)

                logger.info(f"Created process backlog item: {new_process.id}")
                return str(new_process.id)
        except Exception as e:
            logger.error(f"Error creating process backlog item: {e}")
            return None

    async def get_process_backlog_item(
        self, process_id: str
    ) -> Optional[ProcessBacklog]:
        """Get process backlog item by ID."""
        try:
            with self.get_session() as session:
                result = session.execute(
                    select(ProcessBacklog).where(
                        ProcessBacklog.id == process_id)
                ).scalar_one_or_none()

                return result
        except Exception as e:
            logger.error(f"Error retrieving process backlog item: {e}")
            return None

    async def update_process_backlog_status(
        self,
        process_id: str,
        status: str,

        operation_id: Optional[str] = None
    ) -> bool:
        """Update status and optionally add operation_id."""
        try:
            with self.get_session() as session:
                process_item = session.execute(
                    select(ProcessBacklog).where(
                        ProcessBacklog.id == process_id)
                ).scalar_one_or_none()

                if not process_item:
                    logger.warning(
                        f"Process backlog item not found: {process_id}")
                    return False

                process_item.status = status
                process_item.updated_at = datetime.utcnow()

                if operation_id:
                    # Add operation_id to the list if not already present
                    if operation_id not in process_item.operation_ids:
                        process_item.operation_ids = (
                            process_item.operation_ids + [operation_id]
                        )

                session.commit()
                logger.info(
                    f"Updated process backlog {process_id} status to {status}")

                return True
        except Exception as e:
            logger.error(f"Error updating process backlog status: {e}")
            return False

    async def increment_retry_and_set_status(
        self, process_id: str, max_retries: int
    ) -> Optional[dict]:
        """Increment retries and set status using retry threshold.

        Logic:
          * Increment retries atomically
          * If retries > max_retries => status = FAILED
          * Else => status = QUEUED (scheduler will retry)

        Returns dict {retries, status} or None on failure.
        """
        try:
            with self.get_session() as session:
                process_item = session.execute(
                    select(ProcessBacklog).where(
                        ProcessBacklog.id == process_id
                    )
                ).scalar_one_or_none()

                if not process_item:
                    logger.warning(
                        "Backlog item not found for retry increment: %s",
                        process_id,
                    )
                    return None

                # Increment
                current = getattr(process_item, 'retries', 0) or 0
                process_item.retries = current + 1

                # Decide status
                if process_item.retries >= max_retries:
                    process_item.status = 'FAILED'
                else:
                    process_item.status = 'QUEUED'

                process_item.updated_at = datetime.utcnow()
                session.commit()
                logger.info(
                    "Updated retries for %s -> %s (max=%s) status=%s",
                    process_id,
                    process_item.retries,
                    max_retries,
                    process_item.status,
                )
                return {
                    'retries': process_item.retries,
                    'status': process_item.status,
                }
        except Exception as e:
            logger.error(
                "Error incrementing retries / updating status for %s: %s",
                process_id,
                e,
            )
            return None

    async def get_process_backlog_by_status(
        self, status: str
    ) -> List[ProcessBacklog]:
        """Get all process backlog items by status."""
        try:
            with self.get_session() as session:
                results = session.execute(
                    select(ProcessBacklog).where(
                        ProcessBacklog.status == status)
                ).scalars().all()

                return list(results)
        except Exception as e:
            logger.error(
                f"Error retrieving process backlog items by status: {e}")
            return []

    async def save_match_result(
        self,
        cv_checksum: str,
        breakdown: dict,
        vacancy_text: str,
        candidate_snapshot: dict,
        operation_ids: List[str],
        reasoning: Optional[str] = None,
        process_id: Optional[str] = None,
    ) -> bool:
        """Save matching result to database."""
        try:
            with self.get_session() as session:
                now = datetime.utcnow()

                new_match = CVMatchResult(
                    cv_checksum=cv_checksum,
                    breakdown=breakdown,
                    reasoning=reasoning,
                    vacancy_text=vacancy_text,
                    candidate_snapshot=candidate_snapshot,
                    operation_ids=operation_ids or [],
                    process_id=process_id,
                    created_at=now,
                    updated_at=now,
                )
                session.add(new_match)
                session.commit()
                logger.info(
                    f"Saved matching result for checksum: {cv_checksum}"
                )
                return True
        except Exception as e:
            logger.error(f"Error saving matching result: {e}")
            return False

    def get_pending_files_count(self) -> int:
        """Get count of pending files to process (for health check)."""
        try:
            with Session(self.engine) as session:
                result = session.execute(
                    select(func.count(ProcessBacklog.id))
                    .where(ProcessBacklog.status == "QUEUED")
                )
                return result.scalar() or 0
        except Exception as e:
            logger.error(f"Error getting pending files count: {e}")
            return 0

    async def get_cached_match(self, cv_checksum: str, vacancy_text: str) -> Optional[dict]:
        """Get cached match result by CV checksum and vacancy text."""
        try:
            with self.get_session() as session:
                result = session.execute(
                    select(CVMatchResult).where(
                        CVMatchResult.cv_checksum == cv_checksum,
                        CVMatchResult.vacancy_text == vacancy_text
                    )
                ).scalar_one_or_none()

                if result:
                    return {
                        "cv_checksum": result.cv_checksum,
                        "vacancy_text": result.vacancy_text,
                        "breakdown": result.breakdown,
                        "reasoning": result.reasoning,
                        "candidate_snapshot": result.candidate_snapshot,
                        "operation_ids": result.operation_ids,
                        "created_at": result.created_at,
                        "updated_at": result.updated_at
                    }
                return None
        except Exception as e:
            logger.error(f"Error getting cached match result: {e}")
            return None

    def close(self):
        """Close database connection."""
        self.engine.dispose()


database = DatabaseService()
