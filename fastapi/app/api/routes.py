import logging
import os
from datetime import datetime
from typing import Optional
from fastapi import APIRouter, HTTPException, status, Query, Body
from fastapi.responses import JSONResponse
from uuid import UUID
import time
from models.extraction import CVExtractionResponse, ExtractRequest
from models.matching import CVJobMatchResponse, MatchRequest
from models.process import ProcessRequest, ProcessQueueResponse
from services.database import database
from services.common import load_files_from_storage
from services.controllers import extract_cv_data, match_cv_to_job, queue_process_request
import httpx
from services.storage import file_storage
from core.config import settings

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/extract", response_model=CVExtractionResponse)
async def extract_cv_endpoint(
    request: ExtractRequest,
    process_id: Optional[str] = Query(
        None, description="Optional process backlog ID for status tracking")
):
    """
    Extract structured data from CV/Resume files from storage.
    Supports PDF, DOCX, and image formats.
    Can process single file or combine multiple files into one PDF.
    Accepts JSON request with file array: {"files": ["file1.pdf", "file2.jpg"]}
    """
    operation_start_time = time.time()

    try:
        if len(request.files) > 10:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Maximum 10 files allowed"
            )

        file_info, file_bytes, checksum = await load_files_from_storage(request.files)

        validated_result, operation_ids, was_cached, is_scanned = await extract_cv_data(
            file_info, file_bytes, checksum, operation_start_time, process_id
        )

        # Delete the file after successful processing (if enabled)
        if settings.delete_processed_files:
            try:
                await file_storage.delete_file(request.files)
                logger.info(
                    f"Files {request.files} successfully deleted "
                    "after processing."
                )
            except FileNotFoundError:
                logger.warning(
                    f"Files {request.files} not found for deletion."
                )
            except Exception as e:
                logger.error(
                    f"Error deleting files {request.files}: {str(e)}")
        else:
            logger.info(
                f"File deletion disabled - keeping files {request.files}"
            )

        total_duration_ms = int((time.time() - operation_start_time) * 1000)

        return CVExtractionResponse(
            cached=was_cached,
            fields=validated_result,
            is_scanned=is_scanned,
            operation_id=operation_ids[-1] if operation_ids else None,
            processing_time_ms=total_duration_ms
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Unexpected error during CV extraction: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal server error during CV extraction"
        )


@router.post("/match", response_model=CVJobMatchResponse)
async def match_cv_endpoint(
    request: MatchRequest,
    process_id: Optional[str] = Query(
        None, description="Optional process backlog ID for status tracking")
):
    """
    Match a candidate's CV to a job description using LLM.
    Extracts CV data internally and compares it with the provided job description.
    Can process single file or combine multiple files into one PDF.
    Accepts JSON request: {"cv_files": ["file1.pdf"], "vacancy_text": "Job description..."}
    """
    operation_start_time = time.time()

    try:
        if len(request.cv_files) > 10:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Maximum 10 files allowed"
            )

        file_info, file_bytes, checksum = await load_files_from_storage(request.cv_files)

        result, extraction_was_cached = await match_cv_to_job(
            file_info, file_bytes, checksum, request.vacancy_text, operation_start_time, process_id
        )

        # Add extraction cache status as response header for scheduler
        response = JSONResponse(content=result.model_dump())
        response.headers["X-Extraction-Cached"] = str(
            extraction_was_cached).lower()
        response.headers["X-Match-Cached"] = str(
            result.cached).lower()

        # Delete the file after successful processing (if enabled)
        if settings.delete_processed_files:
            try:
                await file_storage.delete_file(request.cv_files)
                logger.info(
                    f"Files {request.cv_files} successfully deleted "
                    "after processing."
                )
            except FileNotFoundError:
                logger.warning(
                    f"Files {request.cv_files} not found for deletion."
                )
            except Exception as e:
                logger.error(
                    f"Error deleting files {request.cv_files}: {str(e)}")
        else:
            logger.info(
                f"File deletion disabled - keeping files {request.cv_files}"
            )

        return response
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Unexpected error during CV matching: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal server error during CV matching"
        )


@router.get("/stats")
async def get_extraction_stats():
    """Get extraction statistics and metrics."""
    try:
        stats = await database.get_extraction_stats()
        return JSONResponse(content=stats)
    except Exception as e:
        logger.error(f"Error getting extraction stats: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve extraction statistics"
        )


@router.post("/process", response_model=ProcessQueueResponse)
async def process_request(request: ProcessRequest) -> ProcessQueueResponse:
    """
    Queue-only process endpoint that validates requests and creates process backlog entries.
    Does not execute any CV extraction or matching operations.
    """
    try:
        result = await queue_process_request(request)
        return result

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Unexpected error in process endpoint: {str(e)}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Internal server error during process request"
        )


@router.get("/health")
async def health_check():
    """Health check endpoint for the main FastAPI service."""
    try:
        # Check database connectivity
        pending_count = database.get_pending_files_count()

        return {
            "status": "healthy",
            "timestamp": datetime.utcnow().isoformat(),
            "service": "fastapi-main",
            "database": {
                "connected": True,
                "pending_files": pending_count
            }
        }
    except Exception as e:
        logger.warning(f"Error in health check: {e}")
        return {
            "status": "unhealthy",
            "timestamp": datetime.utcnow().isoformat(),
            "service": "fastapi-main",
            "database": {
                "connected": False,
                "error": str(e)
            }
        }


@router.get("/scheduler/health")
async def scheduler_health_check():
    """
    Scheduler health check endpoint - proxies to separate scheduler service.
    """

    try:
        # Call the separate scheduler service
        scheduler_url = os.environ.get(
            'SCHEDULER_URL', 'http://scheduler:8001'
        )
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(f"{scheduler_url}/api/v1/status")

            if response.status_code == 200:
                health_data = response.json()
                return {
                    "status": "healthy",
                    "timestamp": datetime.utcnow().isoformat(),
                    "scheduler": health_data
                }
            else:
                return {
                    "status": "unhealthy",
                    "timestamp": datetime.utcnow().isoformat(),
                    "scheduler": {
                        "error": (
                            f"Scheduler service returned "
                            f"{response.status_code}"
                        ),
                        "message": response.text[:200]
                    }
                }
    except httpx.RequestError as e:
        logger.error(f"Error connecting to scheduler service: {e}")
        return {
            "status": "unhealthy",
            "timestamp": datetime.utcnow().isoformat(),
            "scheduler": {
                "error": "Cannot connect to scheduler service",
                "message": str(e)
            }
        }
    except Exception as e:
        logger.error(f"Error getting scheduler health: {e}")
        return {
            "status": "unhealthy",
            "timestamp": datetime.utcnow().isoformat(),
            "scheduler": {
                "error": "Scheduler health check failed",
                "message": str(e)
            }
        }


@router.post("/scheduler/trigger")
async def trigger_scheduler_manually():
    """
    Manually trigger the scheduler to process pending files immediately.
    This proxies the request to the separate scheduler service.
    """

    try:
        logger.info("Manual scheduler trigger requested")

        # Call the separate scheduler service to trigger processing
        scheduler_url = os.environ.get(
            'SCHEDULER_URL', 'http://scheduler:8001'
        )
        async with httpx.AsyncClient(timeout=120.0) as client:
            response = await client.post(f"{scheduler_url}/api/v1/trigger")

            if response.status_code == 200:
                result = response.json()
                return {
                    "status": "success",
                    "message": "Scheduler job triggered successfully",
                    "scheduler_response": result,
                    "timestamp": datetime.utcnow().isoformat()
                }
            else:
                return JSONResponse(
                    status_code=response.status_code,
                    content={
                        "status": "error",
                        "detail": (
                            f"Scheduler service returned "
                            f"{response.status_code}: {response.text[:200]}"
                        ),
                        "timestamp": datetime.utcnow().isoformat()
                    }
                )
    except httpx.RequestError as e:
        logger.error(f"Error connecting to scheduler service: {e}")
        return JSONResponse(
            status_code=503,
            content={
                "status": "error",
                "detail": f"Cannot connect to scheduler service: {str(e)}",
                "timestamp": datetime.utcnow().isoformat()
            }
        )
    except Exception as e:
        logger.error(f"Error during manual scheduler trigger: {e}")
        return JSONResponse(
            status_code=500,
            content={
                "status": "error",
                "detail": f"Failed to trigger scheduler: {str(e)}",
                "timestamp": datetime.utcnow().isoformat()
            }
        )


@router.post("/scheduler/reset-stats")
async def reset_scheduler_stats():
    """
    Reset scheduler statistics. Useful for maintenance.
    This proxies the request to the separate scheduler service.
    """

    try:
        # Call the separate scheduler service to reset stats
        scheduler_url = os.environ.get(
            'SCHEDULER_URL', 'http://scheduler:8001'
        )
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.post(f"{scheduler_url}/api/v1/reset-stats")

            if response.status_code == 200:
                result = response.json()
                return {
                    "status": "success",
                    "message": "Scheduler statistics reset successfully",
                    "scheduler_response": result,
                    "timestamp": datetime.utcnow().isoformat()
                }
            else:
                return JSONResponse(
                    status_code=response.status_code,
                    content={
                        "status": "error",
                        "detail": (
                            f"Scheduler service returned "
                            f"{response.status_code}: {response.text[:200]}"
                        ),
                        "timestamp": datetime.utcnow().isoformat()
                    }
                )
    except httpx.RequestError as e:
        logger.error(f"Error connecting to scheduler service: {e}")
        return JSONResponse(
            status_code=503,
            content={
                "status": "error",
                "detail": f"Cannot connect to scheduler service: {str(e)}",
                "timestamp": datetime.utcnow().isoformat()
            }
        )
    except Exception as e:
        logger.error(f"Error resetting scheduler stats: {e}")
        return JSONResponse(
            status_code=500,
            content={
                "status": "error",
                "detail": f"Failed to reset scheduler statistics: {str(e)}",
                "timestamp": datetime.utcnow().isoformat()
            }
        )


@router.get("/backlog")
async def get_process_backlog_by_status(
    status: str = Query(...,
                        description="One of the valid ProcessBacklog.status values")
):
    """
    Return ProcessBacklog items filtered by status.
    - Validates status against Enum values if the column is an Enum.
    - Falls back to accepting any string if status column is not Enum-typed.
    """
    try:
        from models.database import ProcessBacklog
        from sqlalchemy import select

        # Determine allowed statuses if status column is Enum
        allowed_statuses = None
        try:
            allowed_statuses = getattr(
                ProcessBacklog.status.type, "enums", None)
        except Exception:
            allowed_statuses = None

        if allowed_statuses and status not in allowed_statuses:
            return JSONResponse(
                status_code=400,
                content={
                    "status": "error",
                    "detail": f"Invalid status '{status}'. "
                              f"Allowed: {allowed_statuses}"
                }
            )

        stmt = select(ProcessBacklog).where(
            ProcessBacklog.status == status
        ).order_by(ProcessBacklog.created_at.desc())

        with database.get_session() as session:
            items = session.execute(stmt).scalars().all()

        results = []
        for row in items:
            ts = getattr(row, "created_at", None)
            results.append({
                "id": str(getattr(row, "id", None)) if getattr(row, "id", None) else None,
                "status": getattr(row, "status", None),
                "system_name": getattr(row, "system_name", None),
                "system_id": getattr(row, "system_id", None),
                "process_type": getattr(row, "process_type", None),
                "files": getattr(row, "files", None),
                "vacancy": getattr(row, "vacancy", None),
                "extract_callback": getattr(row, "extract_callback", None),
                "timestamp": ts.isoformat() if ts else None,
            })

        return {
            "status": "ok",
            "query_status": status,
            "total": len(results),
            "items": results,
            "timestamp": datetime.utcnow().isoformat()
        }

    except Exception as e:
        logger.error(f"Error querying backlog by status: {e}")
        return JSONResponse(
            status_code=500,
            content={
                "status": "error",
                "detail": "Failed to retrieve backlog by status"
            }
        )


@router.post("/backlog/requeue")
async def requeue_backlog_item(id: str = Body(..., embed=True)):
    """
    Set a ProcessBacklog item's status back to 'QUEUED' by its id.
    """
    try:
        from models.database import ProcessBacklog
        from sqlalchemy import select

        # Validate id is a UUID
        try:
            backlog_id = UUID(id)
        except Exception:
            return JSONResponse(
                status_code=400,
                content={
                    "status": "error",
                    "detail": "Invalid id format. Must be a UUID string."
                }
            )

        with database.get_session() as session:
            event = session.execute(
                select(ProcessBacklog).where(ProcessBacklog.id == backlog_id)
            ).scalar_one_or_none()

            if not event:
                return JSONResponse(
                    status_code=404,
                    content={
                        "status": "error",
                        "detail": f"Backlog item with id '{id}' not found"
                    }
                )

            previous_status = getattr(event, "status", None)
            event.status = "QUEUED"
            session.commit()

            return {
                "status": "ok",
                "message": "Backlog item re-queued",
                "id": id,
                "previous_status": previous_status,
                "new_status": "QUEUED",
                "timestamp": datetime.utcnow().isoformat()
            }

    except Exception as e:
        logger.error(f"Error re-queuing backlog item: {e}")
        return JSONResponse(
            status_code=500,
            content={
                "status": "error",
                "detail": "Failed to re-queue backlog item"
            }
        )


@router.post("/backlog/cancel")
async def cancel_backlog_item(id: str = Body(..., embed=True)):
    """
    Set a ProcessBacklog item's status to 'CANCELLED' by its id.
    """
    try:
        from models.database import ProcessBacklog
        from sqlalchemy import select

        # Validate id is a UUID
        try:
            backlog_id = UUID(id)
        except Exception:
            return JSONResponse(
                status_code=400,
                content={
                    "status": "error",
                    "detail": "Invalid id format. Must be a UUID string."
                }
            )

        with database.get_session() as session:
            event = session.execute(
                select(ProcessBacklog).where(ProcessBacklog.id == backlog_id)
            ).scalar_one_or_none()

            if not event:
                return JSONResponse(
                    status_code=404,
                    content={
                        "status": "error",
                        "detail": f"Backlog item with id '{id}' not found"
                    }
                )

            previous_status = getattr(event, "status", None)
            event.status = "CANCELLED"
            session.commit()

            return {
                "status": "ok",
                "message": "Backlog item cancelled",
                "id": id,
                "previous_status": previous_status,
                "new_status": "CANCELLED",
                "timestamp": datetime.utcnow().isoformat()
            }

    except Exception as e:
        logger.error(f"Error cancelling backlog item: {e}")
        return JSONResponse(
            status_code=500,
            content={
                "status": "error",
                "detail": "Failed to cancel backlog item"
            }
        )


@router.delete("/process/{process_id}")
async def delete_process_records(process_id: str):
    """
    Delete records from cv_extractions and cv_match_results tables using the process_id.
    The process_id refers to ProcessBacklog.id, and we delete related records from both tables.
    """
    try:
        from models.database import CVExtraction, ProcessBacklog, CVMatchResult
        from sqlalchemy import select, delete
        from uuid import UUID

        # Validate process_id is a UUID
        try:
            process_uuid = UUID(process_id)
        except Exception:
            return JSONResponse(
                status_code=400,
                content={
                    "status": "error",
                    "detail": "Invalid process_id format. Must be a UUID string."
                }
            )

        deleted_records = {
            "cv_extractions": 0,
            "cv_match_results": 0,
        }

        with database.get_session() as session:
            # First, check if the process_backlog record exists
            backlog_exists = session.execute(
                select(ProcessBacklog).where(ProcessBacklog.id == process_uuid)
            ).scalar_one_or_none()

            if not backlog_exists:
                return JSONResponse(
                    status_code=404,
                    content={
                        "status": "error",
                        "detail": f"Process with id '{process_id}' not found"
                    }
                )

            # Delete from cv_extractions table using foreign key relationship
            cv_delete_result = session.execute(
                delete(CVExtraction).where(
                    CVExtraction.process_id == process_uuid)
            )
            deleted_records["cv_extractions"] = cv_delete_result.rowcount

            # Delete from cv_match_results table using foreign key relationship
            match_delete_result = session.execute(
                delete(CVMatchResult).where(
                    CVMatchResult.process_id == process_uuid)
            )
            deleted_records["cv_match_results"] = match_delete_result.rowcount

            session.commit()

        total_deleted = sum(deleted_records.values())

        return {
            "status": "success",
            "message": f"Successfully deleted {total_deleted} records",
            "process_id": process_id,
            "deleted_records": deleted_records,
            "timestamp": datetime.utcnow().isoformat()
        }

    except Exception as e:
        logger.error(f"Error deleting process records: {e}")
        return JSONResponse(
            status_code=500,
            content={
                "status": "error",
                "detail": "Failed to delete process records"
            }
        )
