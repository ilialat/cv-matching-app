import time
import logging
from datetime import datetime
from typing import Tuple, List, Optional
from fastapi import HTTPException, status

from core.config import settings
from core.prompts_extracting import get_prompt_version
from models.extraction import FileInfo, CVExtractionResult
from models.logging import OperationLog, ProcessingTime, calculate_bedrock_cost
from services.storage import file_storage
from services.database import database
from services.bedrock import bedrock_service
from services.validation import validation_service
from utils.helpers import generate_operation_id, format_file_size, sanitize_filename_for_bedrock
from utils.file_combination import FileCombiner

logger = logging.getLogger(__name__)


async def load_files_from_storage(filenames: List[str]) -> Tuple[FileInfo, bytes, str]:
    """
    Load files from storage directory and combine them if necessary.
    Returns (file_info, file_bytes, checksum) for the combined/single file.
    Everything stays in memory - no disk storage for combined files.
    """
    if not filenames:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No files provided"
        )

    if len(filenames) > 10:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Maximum 10 files allowed"
        )

    file_data_list = []
    total_size = 0

    for filename in filenames:
        if not filename.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="All filenames must be non-empty"
            )

        if not FileCombiner.is_supported_format(filename):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported file format for combination: {filename}. "
                       f"Supported formats: PDF, DOCX, DOC, JPG, JPEG, PNG, BMP, TIFF, GIF"
            )

        try:
            file_bytes = await file_storage.load_file(filename)
            file_size = len(file_bytes)
            total_size += file_size

            file_storage.validate_file_size(file_size)

            file_data_list.append((filename, file_bytes))

        except FileNotFoundError:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"File not found: {filename}"
            )
        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Error loading file {filename}: {str(e)}"
            )

    file_storage.validate_file_size(total_size)

    if len(filenames) == 1:
        filename = filenames[0]
        file_bytes = file_data_list[0][1]

        import hashlib
        checksum = hashlib.sha256(file_bytes).hexdigest()

        file_info = FileInfo(
            original_filename=filename,
            file_format=file_storage.get_file_format(filename),
            file_size_bytes=len(file_bytes),
            checksum=checksum
        )

        logger.info(
            f"Processing single file from storage: {filename} "
            f"({format_file_size(len(file_bytes))}) - "
            f"Checksum: {checksum[:16]}..."
        )

        return file_info, file_bytes, checksum

    # Handle multiple files case - combination needed
    try:
        # Combine files using FileCombiner (all in memory)
        combined_pdf_bytes, combined_checksum = FileCombiner.combine_files(
            file_data_list)

        # Create descriptive combined filename
        combined_filename = f"combined_{len(filenames)}_files.pdf"

        # Create FileInfo for the combined file
        file_info = FileInfo(
            original_filename=combined_filename,
            file_format="pdf",  # Combined files are always PDF
            file_size_bytes=len(combined_pdf_bytes),
            checksum=combined_checksum
        )

        logger.info(
            f"Successfully combined {len(filenames)} files from storage into PDF: "
            f"{combined_filename} ({format_file_size(len(combined_pdf_bytes))}) - "
            f"Checksum: {combined_checksum[:16]}..."
        )

        return file_info, combined_pdf_bytes, combined_checksum

    except Exception as e:
        logger.error(f"Failed to combine files from storage: {e}")
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Failed to combine files: {str(e)}"
        )


async def get_or_extract_cv_data(
    file_info: FileInfo,
    file_bytes: bytes,
    checksum: str,
    operation_start_time: float,
    operation_type: str = "cv_extraction",
    process_id: Optional[str] = None
) -> Tuple[CVExtractionResult, List[str], bool, bool]:
    """
    Get CV data from cache or extract it using Bedrock.
    Returns (cv_data, operation_ids, was_cached, is_scanned)
    """
    operation_ids = []
    is_scanned = False
    cached_result = await database.get_cached_extraction(checksum)
    if cached_result:
        logger.info(f"Cache hit for checksum: {checksum[:16]}...")

        cache_operation_id = generate_operation_id(checksum, 1)
        cache_log = OperationLog(
            operation_id=cache_operation_id,
            document_checksum=checksum,
            timestamp=datetime.utcnow(),
            operation_type=operation_type,
            attempt_number=1,
            is_final_attempt=True,
            max_retries=0,
            status="success",
            prompt_version=get_prompt_version(),
            file_info=file_info.dict(),
            processing_time=ProcessingTime(
                bedrock_call_duration_ms=0,
                total_operation_duration_ms=int(
                    (time.time() - operation_start_time) * 1000),
                validation_duration_ms=0
            ),
            cache_hit=True,
        )

        await database.log_operation(cache_log)
        operation_ids.append(cache_operation_id)

        # Get is_scanned value from the cached file_info
        is_scanned = cached_result.file_info.is_scanned
        logger.info(f"DEBUG: Retrieved is_scanned={is_scanned} from cache")

        return cached_result.extraction_result, operation_ids, True, is_scanned

    logger.info(f"No cache hit. Processing with Bedrock...")

    sanitized_filename = sanitize_filename_for_bedrock(
        file_info.original_filename)
    logger.info(
        f"Using sanitized filename for Bedrock: '{sanitized_filename}' (original: '{file_info.original_filename}')")

    (
        extracted_data,
        usage_info,
        error_msg,
        duration_ms,
        is_scanned
    ) = await bedrock_service.extract_cv_data(
        file_bytes=file_bytes,
        file_format=file_info.file_format,
        filename=sanitized_filename
    )

    # Update file_info with is_scanned value
    file_info.is_scanned = is_scanned

    usage_logs = [{
        "attempt": 1,
        "usage": usage_info,
        "error": error_msg,
        "duration_ms": duration_ms
    }]
    final_error = error_msg

    for i, usage_log in enumerate(usage_logs):
        attempt_number = usage_log["attempt"]
        is_final_attempt = (i == len(usage_logs) - 1)
        operation_id = generate_operation_id(checksum, attempt_number)
        operation_ids.append(operation_id)

        status_value = "success" if usage_log["error"] is None else "failure"

        operation_log = OperationLog(
            operation_id=operation_id,
            document_checksum=checksum,
            timestamp=datetime.utcnow(),
            operation_type=operation_type,
            attempt_number=attempt_number,
            is_final_attempt=is_final_attempt,
            max_retries=0,
            status=status_value,
            error_message=usage_log["error"],
            bedrock_usage=usage_log["usage"],
            prompt_version=get_prompt_version(),
            file_info=file_info.dict(),
            processing_time=ProcessingTime(
                bedrock_call_duration_ms=usage_log["duration_ms"],
                total_operation_duration_ms=int(
                    (time.time() - operation_start_time) * 1000),
                validation_duration_ms=0
            ),
            estimated_cost_usd=calculate_bedrock_cost(
                usage_log["usage"]) if usage_log["usage"] else None,
            cache_hit=False,
        )

        await database.log_operation(operation_log)

    if extracted_data is None:
        logger.error(f"All extraction attempts failed: {final_error}")
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Failed to extract CV data: {final_error}"
        )

    validated_result, field_metrics, validation_duration_ms = await validation_service.validate_and_normalize(extracted_data)

    if validated_result is None:
        logger.error("Validation failed for extracted data")
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Failed to validate extracted CV data"
        )

    if operation_ids and operation_type == "cv_extraction":
        try:
            with database.get_session() as session:
                from models.database import OperationLog as OperationLogModel
                from sqlalchemy import select

                last_log = session.execute(
                    select(OperationLogModel).where(
                        OperationLogModel.operation_id == operation_ids[-1])
                ).scalar_one_or_none()

                if last_log:
                    last_log.fields_extracted = field_metrics.dict()
                    if last_log.processing_time is not None:
                        last_log.processing_time["validation_duration_ms"] = validation_duration_ms
                        last_log.processing_time["total_operation_duration_ms"] = int(
                            (time.time() - operation_start_time) * 1000)

                    session.commit()
        except Exception as e:
            logger.warning(f"Failed to update operation log: {e}")

    save_success = await database.save_extraction_result(
        checksum=checksum,
        extraction_result=validated_result,
        operation_ids=operation_ids,
        file_info=file_info,
        process_id=process_id  # Pass the process_id here
    )

    if not save_success:
        logger.warning("Failed to save extraction result to database")

    return validated_result, operation_ids, False, is_scanned
