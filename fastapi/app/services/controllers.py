import time
import logging
from datetime import datetime
from typing import Optional, List, Tuple
from fastapi import HTTPException, status
from core.config import settings
from core.prompts_matching import get_matching_prompt_version
from models.extraction import CVExtractionResult, FileInfo
from models.matching import CVJobMatchResponse, MatchingBreakdown
from models.process import ProcessRequest, ProcessQueueResponse
from models.logging import (
    OperationLog,
    ProcessingTime,
    calculate_bedrock_cost,
)

from services.database import database
from services.matching import matching_service
from services.storage import file_storage
from services.common import get_or_extract_cv_data
from utils.helpers import generate_operation_id, format_file_size

logger = logging.getLogger(__name__)


async def extract_cv_data(
    file_info: FileInfo,
    file_bytes: bytes,
    checksum: str,
    operation_start_time: float,
    process_id: Optional[str] = None
) -> Tuple[CVExtractionResult, List[str], bool, bool]:
    """
    Controller function for CV data extraction.

    Args:
        file_info: File information object
        file_bytes: File content as bytes
        checksum: File checksum
        operation_start_time: Start time for performance tracking
        process_id: Optional process backlog ID for status tracking

    Returns:
        Tuple of (validated_result, operation_ids, was_cached, is_scanned)
    """
    try:
        # Update process backlog status to PROCESSING if process_id provided
        if process_id:
            await database.update_process_backlog_status(
                process_id, "PROCESSING"
            )
            logger.info(
                "Updated process backlog %s status to PROCESSING",
                process_id,
            )

        # Perform CV extraction
        validated_result, operation_ids, was_cached, is_scanned = (
            await get_or_extract_cv_data(
                file_info,
                file_bytes,
                checksum,
                operation_start_time,
                "cv_extraction",
                process_id
            )
        )

        # Update file_info with is_scanned value for logs
        file_info.is_scanned = is_scanned

        # Update process backlog status to SUCCEEDED if process_id provided
        if process_id:
            # Link the latest operation_id to the process backlog
            latest_operation_id = operation_ids[-1] if operation_ids else None
            await database.update_process_backlog_status(
                process_id, "SUCCEEDED", latest_operation_id
            )
            logger.info(
                "Updated process backlog %s status to SUCCEEDED",
                process_id,
            )

        return validated_result, operation_ids, was_cached, is_scanned

    except Exception as e:
        # Retry-aware status update: only mark FAILED if retries exceeded
        if process_id:
            max_sched_retries = getattr(
                settings, 'scheduler_max_retries_per_file', 2
            )
            result = await database.increment_retry_and_set_status(
                process_id, max_sched_retries
            )
            if result:
                logger.error(
                    "Process %s extraction failed (retries=%s/%s) -> "
                    "status=%s: %s",
                    process_id,
                    result['retries'],
                    max_sched_retries,
                    result['status'],
                    e,
                )
            else:
                logger.error(
                    "Process %s extraction failed; could not update retries:"
                    " %s",
                    process_id,
                    e,
                )

        # Re-raise the exception to be handled by the route handler
        raise


async def match_cv_to_job(
    cv_file_info: FileInfo,
    cv_file_bytes: bytes,
    cv_checksum: str,
    vacancy_text: str,
    operation_start_time: float,
    process_id: Optional[str] = None
) -> tuple[CVJobMatchResponse, bool]:
    """
    Controller function for CV to job matching.

    Args:
        cv_file_info: CV file information object
        cv_file_bytes: CV file content as bytes
        cv_checksum: CV file checksum
        vacancy_text: Job description text
        operation_start_time: Start time for performance tracking
        process_id: Optional process backlog ID for status tracking

    Returns:
        Tuple of (CVJobMatchResponse object, extraction_was_cached)
    """
    operation_ids = []

    try:
        # Update process backlog status to PROCESSING if process_id provided
        if process_id:
            await database.update_process_backlog_status(
                process_id, "PROCESSING"
            )
            logger.info(
                "Updated process backlog %s status to PROCESSING",
                process_id,
            )

        # Validate vacancy text
        if not vacancy_text or not vacancy_text.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Vacancy text is required"
            )

        vacancy_text = vacancy_text.strip()

        logger.info(
            "Processing CV matching: %s - Checksum: %s...",
            cv_file_info.original_filename,
            cv_checksum[:16],
        )
        logger.info(f"Vacancy text length: {len(vacancy_text)} characters")

        # Check if we have a cached match result
        cached_match = await database.get_cached_match(cv_checksum, vacancy_text)

        if cached_match:
            logger.info(
                f"Using cached match result for CV: {cv_checksum[:16]}...")

            # We still need to extract CV data for consistent response structure
            extracted_data, _, was_cached, is_scanned = await get_or_extract_cv_data(
                cv_file_info,
                cv_file_bytes,
                cv_checksum,
                operation_start_time,
                "cv_extraction",
                process_id
            )

            # Update file_info with is_scanned value for operation logs
            cv_file_info.is_scanned = is_scanned

            # Create cached response
            total_duration_ms = int(
                (time.time() - operation_start_time) * 1000)
            return CVJobMatchResponse(
                breakdown=MatchingBreakdown(**cached_match["breakdown"]),
                candidate=extracted_data,
                vacancy_text=vacancy_text,
                reasoning=cached_match["reasoning"],
                operation_id=cached_match["operation_ids"][-1] if cached_match["operation_ids"] else None,
                processing_time_ms=total_duration_ms,
                is_scanned=is_scanned,
                cached=True
            ), was_cached

        # No cache hit, extract CV data first
        extracted_data, _, was_cached, is_scanned = await get_or_extract_cv_data(
            cv_file_info,
            cv_file_bytes,
            cv_checksum,
            operation_start_time,
            "cv_extraction",
            process_id
        )

        # Update file_info with is_scanned value for operation logs
        cv_file_info.is_scanned = is_scanned

        logger.info("Starting CV-to-job matching...")

        # Perform matching with retry logic
        matching_result, matching_usage_logs, matching_error = (
            await matching_service.match_with_retry(
                candidate_data=extracted_data,
                vacancy_text=vacancy_text,
            )
        )
    # Log all matching attempts
        for i, usage_log in enumerate(matching_usage_logs):
            attempt_number = usage_log["attempt"]
            is_final_attempt = (i == len(matching_usage_logs) - 1)
            operation_id = generate_operation_id(
                cv_checksum + "_match", attempt_number)
            operation_ids.append(operation_id)

            if usage_log["error"] is None:
                status_value = "success"
            else:
                status_value = "failure"

            operation_log = OperationLog(
                operation_id=operation_id,
                document_checksum=cv_checksum,
                timestamp=datetime.utcnow(),
                operation_type="cv_matching",
                attempt_number=attempt_number,
                is_final_attempt=is_final_attempt,
                max_retries=0,
                status=status_value,
                error_message=usage_log["error"],
                bedrock_usage=usage_log["usage"],
                prompt_version=get_matching_prompt_version(),
                file_info=cv_file_info.dict(),
                processing_time=ProcessingTime(
                    bedrock_call_duration_ms=usage_log["duration_ms"],
                    total_operation_duration_ms=int(
                        (time.time() - operation_start_time) * 1000),
                    validation_duration_ms=0
                ),
                estimated_cost_usd=calculate_bedrock_cost(
                    usage_log["usage"]) if usage_log["usage"] else None,
                cache_hit=was_cached,
            )

            await database.log_operation(operation_log)
    # Check if matching was successful
        if matching_result is None:
            logger.error(f"All matching attempts failed: {matching_error}")
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    "Failed to match CV to job after "
                    f"matching attempt: {matching_error}"
                ),
            )

        total_duration_ms = int((time.time() - operation_start_time) * 1000)

        logger.info(
            "Successfully matched CV to job. Total time: %sms",
            total_duration_ms,
        )
    # Update process backlog status to SUCCEEDED if process_id provided
        if process_id:
            # Link the latest operation_id to the process backlog
            latest_operation_id = operation_ids[-1] if operation_ids else None
            await database.update_process_backlog_status(
                process_id, "SUCCEEDED", latest_operation_id
            )
            logger.info(
                "Updated process backlog %s status to SUCCEEDED",
                process_id,
            )

        # Persist the matching result
        try:
            await database.save_match_result(
                cv_checksum=cv_checksum,
                breakdown=matching_result.breakdown.model_dump(),
                vacancy_text=vacancy_text,
                candidate_snapshot=extracted_data.model_dump(),
                operation_ids=operation_ids,
                reasoning=matching_result.reasoning,
                process_id=process_id,  # ADD THIS LINE
            )
        except Exception as e:
            logger.error(f"Failed to persist matching result: {e}")

        return CVJobMatchResponse(
            breakdown=matching_result.breakdown,
            candidate=extracted_data,
            vacancy_text=vacancy_text,
            reasoning=matching_result.reasoning,
            operation_id=operation_ids[-1] if operation_ids else None,
            processing_time_ms=total_duration_ms,
            is_scanned=is_scanned,
            cached=False
        ), was_cached

    except HTTPException:
        # Retry-aware status update
        if process_id:
            max_sched_retries = getattr(
                settings, 'scheduler_max_retries_per_file', 2
            )
            result = await database.increment_retry_and_set_status(
                process_id, max_sched_retries
            )
            if result:
                logger.error(
                    "Process %s match failed (HTTPException) (retries=%s/%s)"
                    " -> status=%s",
                    process_id,
                    result['retries'],
                    max_sched_retries,
                    result['status'],
                )
            else:
                logger.error(
                    "Process %s match failed (HTTPException); could not "
                    "update retries",
                    process_id,
                )
        raise

    except Exception as e:
        # Retry-aware status update
        if process_id:
            max_sched_retries = getattr(
                settings, 'scheduler_max_retries_per_file', 2
            )
            result = await database.increment_retry_and_set_status(
                process_id, max_sched_retries
            )
            if result:
                logger.error(
                    "Process %s match failed (retries=%s/%s) -> status=%s: "
                    "%s",
                    process_id,
                    result['retries'],
                    max_sched_retries,
                    result['status'],
                    e,
                )
            else:
                logger.error(
                    "Process %s match failed; could not update retries: %s",
                    process_id,
                    e,
                )
        logger.error(
            f"Unexpected error during CV matching: {str(e)}"
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal server error during CV matching"
        )


async def queue_process_request(
    request: ProcessRequest,
) -> ProcessQueueResponse:
    """
    Controller function for queue-only process requests.
    Validates request, performs file validation, and creates process backlog
    entry.

    Args:
        request: ProcessRequest object with all request data

    Returns:
        ProcessQueueResponse with success status and process ID
    """
    try:
        # Validate extract_callback and matching_callback URLs
        callbacks = {
            "extract_callback": request.extract_callback,
            "matching_callback": request.matching_callback,
        }
        for callback_name, callback_url in callbacks.items():
            if callback_url and not (
                callback_url.startswith("http://")
                or callback_url.startswith("https://")
            ):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Invalid {callback_name} URL. "
                        "Must start with http:// or https://"
                    ),
                )

        # 1. Hash validation
        expected_hash = _compute_request_hash(request)

        logger.info("Hash validation debug:")
        logger.info(f"  Received hash: {request.hash}")
        logger.info(f"  Expected hash: {expected_hash}")

        if request.hash != expected_hash:
            logger.warning(
                "Invalid hash for request from %s:%s",
                request.system_name,
                request.system_id,
            )
            logger.warning(
                "Hash mismatch - received: %s, expected: %s",
                request.hash,
                expected_hash,
            )

            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid hash"
            )

        # 2. File validation
        total_size = 0
        for filename in request.files:
            file_size = file_storage.validate_stored_file(filename)
            total_size += file_size

        logger.info(
            "File validation passed: %s files, total size: %s",
            len(request.files),
            format_file_size(total_size),
        )
    # 3. Create process backlog entry
        process_id = await database.create_process_backlog_item(
            system_name=request.system_name,
            system_id=request.system_id,
            process_type=request.process_type,
            files=request.files,
            date=request.date,
            vacancy=request.vacancy,
            extract_callback=request.extract_callback,
            matching_callback=request.matching_callback
        )

        if not process_id:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to create process backlog entry"
            )

        logger.info(
            "Created process backlog entry %s for %s:%s",
            process_id,
            request.system_name,
            request.system_id,
        )

        # 4. Return success response
        return ProcessQueueResponse(
            success=True,
            process_id=process_id,
            status="QUEUED"
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            "Unexpected error in process queue controller: %s",
            str(e),
        )

        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal server error during process request"
        )


def _compute_request_hash(request: ProcessRequest) -> str:
    """Compute SHA256 hash for request validation."""
    import hashlib

    # Convert files array to string for hashing
    files_string = "|".join(sorted(request.files)) if isinstance(
        request.files, list) else str(request.files)

    hash_components = [
        request.system_name,
        str(request.system_id),
        str(request.process_type),
        request.extract_callback,
        request.matching_callback or "",
        files_string,
        request.vacancy or "",
        request.date.isoformat(),
        settings.secret_key
    ]

    hash_string = "|".join(hash_components)

    logger.info("Hash computation debug:")

    logger.info(f"  Hash components: {hash_components}")
    logger.info(f"  Hash string: '{hash_string}'")
    logger.info(f"  Secret key: '{settings.secret_key}'")
    logger.info(f"  Date isoformat: '{request.date.isoformat()}'")

    computed_hash = hashlib.sha256(hash_string.encode('utf-8')).hexdigest()
    logger.info(f"  Computed hash: {computed_hash}")
    return computed_hash
