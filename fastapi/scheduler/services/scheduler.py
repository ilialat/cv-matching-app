import logging
import asyncio
from typing import Optional
from datetime import datetime
from sqlalchemy import select, func
from models.database import ProcessBacklog
from services.database import database
from core.config import settings

from apscheduler.schedulers.background import BackgroundScheduler
import httpx
import os

logger = logging.getLogger(__name__)

# Global scheduler instance for proper shutdown
_scheduler: Optional[BackgroundScheduler] = None

# Scheduler health metrics
_scheduler_stats = {
    "last_run": None,
    "last_successful_run": None,
    "total_runs": 0,
    "successful_runs": 0,
    "failed_runs": 0,
    "files_processed": 0,
    "last_error": None,
    "is_running": False
}


def process_pending_events():
    """
    Synchronous wrapper for the async processing function.
    APScheduler requires sync functions.
    """
    _scheduler_stats["last_run"] = datetime.now()
    _scheduler_stats["total_runs"] += 1
    _scheduler_stats["is_running"] = True

    try:
        # Create new event loop if none exists
        try:
            loop = asyncio.get_event_loop()
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

        files_processed = loop.run_until_complete(
            _process_pending_events_async())

        # Update success metrics
        _scheduler_stats["last_successful_run"] = datetime.now()
        _scheduler_stats["successful_runs"] += 1
        _scheduler_stats["files_processed"] += files_processed
        _scheduler_stats["last_error"] = None

    except Exception as e:
        _scheduler_stats["failed_runs"] += 1
        _scheduler_stats["last_error"] = str(e)
        logger.error(f"Error in process_pending_events wrapper: {e}")
    finally:
        _scheduler_stats["is_running"] = False


async def _process_pending_events_async():
    """
    Async implementation of event processing with concurrent file processing.
    Returns the number of files processed.
    """
    files_processed = 0

    try:
        with database.get_session() as session:
            events = session.execute(
                select(ProcessBacklog).where(
                    ProcessBacklog.status == 'QUEUED',
                    ProcessBacklog.process_type.in_([0, 1])
                )
                .order_by(ProcessBacklog.created_at.asc())
                .limit(settings.scheduler_max_files_per_run)
            ).scalars().all()

            if not events:
                logger.debug("No pending backlog items to process")
                return files_processed

            logger.info("Found %s backlog items to process", len(events))

            # Process files concurrently instead of sequentially
            max_concurrent = min(
                len(events), getattr(settings, 'scheduler_max_concurrent', 3)
            )
            logger.info(
                "Processing files with max concurrency: %s", max_concurrent
            )

            # Create semaphore to limit concurrent processing
            semaphore = asyncio.Semaphore(max_concurrent)

            # Process all files concurrently
            tasks = []
            for event in events:
                tasks.append(asyncio.create_task(
                    _process_single_file_with_semaphore(
                        semaphore, event, session
                    )
                ))

            # Wait for all tasks to complete
            results = await asyncio.gather(*tasks, return_exceptions=True)

            # Process results and handle errors individually
            for i, result in enumerate(results):
                event = events[i]
                if isinstance(result, bool) and result:
                    files_processed += 1
                    logger.info(
                        "Successfully completed processing %s",
                        getattr(event, 'files', 'unknown')
                    )
                elif isinstance(result, Exception):
                    logger.error(
                        "Task failed with exception for %s: %s",
                        getattr(event, 'files', 'unknown'),
                        result,
                    )
                    # Item will be re-queued by worker on transient failures
                else:
                    logger.warning(
                        "Processing failed for %s, will retry in next run",
                        getattr(event, 'files', 'unknown')
                    )
                    # Item will be re-queued by worker on transient failures

            # Commit all changes at once
            session.commit()

    except Exception as e:
        logger.error(f"Error in _process_pending_events_async: {e}")

    return files_processed


async def _send_callback_notification(
    callback_url: str,
    event: ProcessBacklog,
    result_payload: Optional[dict] = None,
    error_message: Optional[str] = None,
    callback_type: str = "extract"
) -> bool:
    """
    Send callback notification to the provided URL.

    Args:
        callback_url: The URL to send the callback to
        event: The ProcessBacklog event
        result_payload: The processing result payload (for success)
        error_message: Error message (for failure)
        callback_type: Type of callback ("extract" or "match")

    Returns:
        bool: True if callback was sent successfully, False otherwise
    """
    try:
        # Build callback payload according to documentation specs
        if event.status == 'SUCCEEDED' and result_payload:
            if callback_type == "extract":
                # Extract callback format
                callback_payload = {
                    "system_name": event.system_name,
                    "system_id": event.system_id,
                    "process_id": str(event.id),
                    "cached": result_payload.get("cached", False),
                    "fields": result_payload.get("fields", {}),
                    "is_scanned": result_payload.get("is_scanned", False),
                    "operation_id": result_payload.get("operation_id"),
                    "processing_time_ms": result_payload.get(
                        "processing_time_ms", 0
                    )
                }
            else:  # match callback
                # Match callback format
                callback_payload = {
                    "system_name": event.system_name,
                    "system_id": event.system_id,
                    "process_id": str(event.id),
                    "cached": result_payload.get("cached"),
                    "breakdown": result_payload.get("breakdown", {}),
                    "candidate": result_payload.get("candidate", {}),
                    "vacancy_text": event.vacancy or "",
                    "reasoning": result_payload.get("reasoning"),
                    "operation_id": result_payload.get("operation_id"),
                    "processing_time_ms": result_payload.get("processing_time_ms", 0)
                }
        else:
            # For failures, send minimal error payload
            callback_payload = {
                "system_name": event.system_name,
                "system_id": event.system_id,
                "process_id": str(event.id),
                "status": "FAILED",
                "error": error_message or "Processing failed",
                "retries": event.retries
            }
            callback_payload["error"] = error_message

        # Log the callback payload for debugging
        logger.info(
            "Sending %s callback to %s for process %s. Payload: %s",
            callback_type,
            callback_url,
            event.id,
            callback_payload
        )

        # Send callback with timeout
        timeout = httpx.Timeout(connect=10.0, read=30.0, write=10.0, pool=10.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                callback_url,
                json=callback_payload,
                headers={"Content-Type": "application/json"}
            )

            if response.status_code in [200, 201, 202]:
                logger.info(
                    "Callback sent successfully to %s for process %s (status: %s)",
                    callback_url,
                    event.id,
                    response.status_code
                )
                return True
            else:
                logger.warning(
                    "Callback failed - server responded with %s for process %s: %s",
                    response.status_code,
                    event.id,
                    response.text[:200]
                )
                return False

    except httpx.RequestError as e:
        logger.error(
            "Callback failed - network error for process %s to %s: %s",
            event.id,
            callback_url,
            str(e)
        )
        return False
    except Exception as e:
        logger.error(
            "Callback failed - unexpected error for process %s to %s: %s",
            event.id,
            callback_url,
            str(e)
        )
        return False


async def _send_success_callbacks(event: ProcessBacklog, result_payload: dict):
    """Send callback notifications for successful processing."""
    if event.process_type == 0:
        # Extract-only process: result_payload is from /extract endpoint
        if event.extract_callback:
            await _send_callback_notification(
                event.extract_callback,
                event,
                result_payload,
                callback_type="extract"
            )
    else:
        # Extract+match process: result_payload is from /match endpoint
        # Send extract callback with candidate data (extraction results)
        if event.extract_callback:
            # Create extract-style payload from match response
            extract_payload = {
                "cached": result_payload.get("extraction_cached", result_payload.get("cached", False)),
                "fields": result_payload.get("candidate", {}),
                "is_scanned": result_payload.get("is_scanned", False),
                "operation_id": result_payload.get("operation_id"),
                "processing_time_ms": result_payload.get("processing_time_ms", 0)
            }
            await _send_callback_notification(
                event.extract_callback,
                event,
                extract_payload,
                callback_type="extract"
            )

        # Send matching callback with full match response
        if event.matching_callback:
            await _send_callback_notification(
                event.matching_callback,
                event,
                result_payload,
                callback_type="match"
            )


async def _send_failure_callbacks(event: ProcessBacklog, error_message: str):
    """Send callback notifications for failed processing."""
    # Send extract callback for both extract-only and extract+match
    if event.extract_callback:
        await _send_callback_notification(
            event.extract_callback,
            event,
            error_message=error_message
        )

    # Send matching callback only for extract+match processes
    if event.process_type == 1 and event.matching_callback:
        await _send_callback_notification(
            event.matching_callback,
            event,
            error_message=error_message
        )


async def _process_single_file_with_semaphore(
    semaphore: asyncio.Semaphore,
    event: ProcessBacklog,
    session,
):
    """
    Process a single backlog item with semaphore-controlled concurrency.
    """
    async with semaphore:
        return await _process_single_file(event, session)


async def _process_single_file(event: ProcessBacklog, session):
    """
    Process a single backlog item by calling internal API endpoints based on
    process_type:
      - 0: POST /extract
      - 1: POST /match
    Updates ProcessBacklog.status accordingly.
    """
    # Handle both old string format and new array format
    files_data = getattr(event, 'files', None)
    if isinstance(files_data, list):
        file_names = files_data
        display_name = f"{len(file_names)} files"
    else:
        # Legacy single file format
        file_names = [files_data] if files_data else []
        display_name = files_data or 'unknown'

    # Refresh event to capture any status changes (e.g., cancel)
    try:
        session.refresh(event)
    except Exception:
        pass

    # Retry threshold from settings
    max_retries = getattr(settings, 'scheduler_max_retries_per_file', 2)
    current_retries = getattr(event, 'retries', 0) or 0

    # If retries already exceeded the limit, mark as FAILED
    if current_retries > max_retries:
        event.status = 'FAILED'
        logger.warning(
            "[%s] Skipping item - retries (%s) exceeded max (%s)",
            display_name,
            current_retries,
            max_retries,
        )
        return False

    # Skip if canceled or no longer queued
    if event.status == 'CANCELLED':
        logger.info(
            "[%s] Skipping cancelled backlog item (status = CANCELLED)",
            display_name,
        )
        return False

    # Only process when status is QUEUED or PROCESSING
    if event.status not in ('QUEUED', 'PROCESSING'):
        logger.info(
            "[%s] Skipping backlog item (status = %s)",
            display_name,
            event.status,
        )
        return False

    # If currently queued, mark as processing
    if event.status == 'QUEUED':
        try:
            event.status = 'PROCESSING'
        except Exception:
            pass

    logger.info(
        "[%s] Processing queued backlog item (type=%s)",
        display_name,
        event.process_type,
    )

    # Build endpoint URL
    base = settings.api_base_url.rstrip('/')
    prefix = settings.api_prefix.strip('/')
    url_extract = f"{base}/{prefix}/extract"
    url_match = f"{base}/{prefix}/match"

    try:
        # Validate files exist and are not empty
        for file_name in file_names:
            file_path = f"{settings.storage_path}/{file_name}"

            # Check file exists and get size
            try:
                file_size = os.path.getsize(file_path)
                if file_size == 0:
                    logger.error(
                        "[%s] File %s is empty (0 bytes). Marking FAILED",
                        display_name,
                        file_name,
                    )
                    event.status = 'FAILED'
                    # Send failure callback notifications
                    await _send_failure_callbacks(
                        event,
                        f"File {file_name} is empty (0 bytes)"
                    )
                    return False
            except FileNotFoundError:
                logger.error("[%s] File not found: %s",
                             display_name, file_path)
                # Transient: increment retries, then re-queue or fail
                event.retries = (getattr(event, 'retries', 0) or 0) + 1
                if event.retries > max_retries:
                    event.status = 'FAILED'
                    error_msg = f"File not found: {file_path}"
                    logger.error(
                        "[%s] Retry limit reached (%s). Marking FAILED (file not found)",
                        display_name,
                        max_retries,
                    )
                    # Send failure callback notifications
                    await _send_failure_callbacks(event, error_msg)
                else:
                    event.status = 'QUEUED'
                return False
            except Exception as e:
                logger.error("[%s] Could not stat file %s: %s",
                             display_name, file_name, e)
                # Transient: increment retries, then re-queue or fail
                event.retries = (getattr(event, 'retries', 0) or 0) + 1
                if event.retries > max_retries:
                    event.status = 'FAILED'
                    error_msg = f"Could not stat file {file_name}: {str(e)}"
                    logger.error(
                        "[%s] Retry limit reached (%s). Marking FAILED (stat error)",
                        display_name,
                        max_retries,
                    )
                    # Send failure callback notifications
                    await _send_failure_callbacks(event, error_msg)
                else:
                    event.status = 'QUEUED'
                return False

        # Build params for query string
        params = {'process_id': str(event.id)}

        # Call appropriate endpoint
        read_timeout = getattr(settings, 'bedrock_read_timeout', 3600)
        connect_timeout = getattr(settings, 'bedrock_connect_timeout', 60)
        timeout = httpx.Timeout(
            connect=connect_timeout,
            read=read_timeout,
            write=60.0,
            pool=60.0,
        )
        async with httpx.AsyncClient(timeout=timeout) as client:
            if event.process_type == 0:
                # Extract endpoint - send JSON payload with file names
                json_payload = {"files": file_names}
                resp = await client.post(
                    url_extract,
                    json=json_payload,
                    params=params,
                    headers={"Content-Type": "application/json"}
                )
            else:
                # Match endpoint - send JSON payload with CV files and vacancy
                if not event.vacancy:
                    logger.error(
                        "[%s] Missing vacancy for match process",
                        display_name,
                    )
                    event.status = 'FAILED'
                    # Send failure callback notifications
                    await _send_failure_callbacks(
                        event,
                        "Missing vacancy text for match process"
                    )
                    return False
                json_payload = {
                    "cv_files": file_names,
                    "vacancy_text": event.vacancy
                }
                resp = await client.post(
                    url_match,
                    json=json_payload,
                    params=params,
                    headers={"Content-Type": "application/json"}
                )

        if resp.status_code == 200:
            # Extract operation_id if present
            try:
                payload = resp.json()
                op_id = (
                    payload.get('operation_id') or
                    payload.get('operationIds', [None])[-1]
                )
                if op_id:
                    event.operation_ids = (event.operation_ids or []) + [op_id]

                # Extract extraction cache status from response header if present
                extraction_cached_header = resp.headers.get(
                    "X-Extraction-Cached")
                if extraction_cached_header:
                    extraction_cached = extraction_cached_header.lower() == "true"
                    # Store both in the payload for callbacks
                    payload["extraction_cached"] = extraction_cached
                    payload["cached"] = extraction_cached

                # Extract match cache status from response header for matching endpoint
                match_cached_header = resp.headers.get("X-Match-Cached")
                if match_cached_header:
                    match_cached = match_cached_header.lower() == "true"
                    payload["match_cached"] = match_cached
                    # For matching, update the main cached field if this is a match response
                    if "candidate" in payload or "breakdown" in payload:
                        payload["cached"] = match_cached

            except Exception:
                pass

            event.status = 'SUCCEEDED'
            logger.info("[%s] Processed successfully via API", display_name)

            # Send callback notification for successful processing
            await _send_success_callbacks(event, payload)

            return True

        # Non-200: retry up to max_retries (incl. "permanent" statuses)
        logger.warning(
            "[%s] API call failed (status=%s): %s",
            display_name,
            resp.status_code,
            resp.text[:200],
        )

        # Increment retries, then re-queue or fail when threshold reached
        event.retries = (getattr(event, 'retries', 0) or 0) + 1
        if event.retries > max_retries:
            event.status = 'FAILED'
            error_msg = (
                f"API call failed with HTTP {resp.status_code}: "
                f"{resp.text[:200]}"
            )
            logger.error(
                "[%s] Retry limit reached (%s). Marking FAILED (HTTP %s)",
                display_name,
                max_retries,
                resp.status_code,
            )
            # Send failure callback notifications
            await _send_failure_callbacks(event, error_msg)
        else:
            event.status = 'QUEUED'
        return False

    except httpx.RequestError as e:
        logger.error("[%s] HTTP error: %s", display_name, e)
        # Transient: increment retries, then re-queue or fail
        event.retries = (getattr(event, 'retries', 0) or 0) + 1
        if event.retries > max_retries:
            event.status = 'FAILED'
            error_msg = f"HTTP request error: {str(e)}"
            logger.error(
                "[%s] Retry limit reached (%s). Marking FAILED (HTTP error)",
                display_name,
                max_retries,
            )
            # Send failure callback notifications
            await _send_failure_callbacks(event, error_msg)
        else:
            event.status = 'QUEUED'
        return False
    except Exception as e:
        logger.error("[%s] Unexpected error: %s", display_name, e)
        # Transient: increment retries, then re-queue or fail
        event.retries = (getattr(event, 'retries', 0) or 0) + 1
        if event.retries > max_retries:
            event.status = 'FAILED'
            error_msg = f"Unexpected error: {str(e)}"
            logger.error(
                "[%s] Retry limit reached (%s). Marking FAILED (unexpected)",
                display_name,
                max_retries,
            )
            # Send failure callback notifications
            await _send_failure_callbacks(event, error_msg)
        else:
            event.status = 'QUEUED'
        return False


def start_scheduler():
    """
    Start the background scheduler for processing pending events.
    """
    global _scheduler

    if _scheduler is not None:
        logger.warning("Scheduler already started")
        return

    _scheduler = BackgroundScheduler()

    # Configure polling interval from settings or default to 1 minute
    interval_minutes = settings.scheduler_interval_minutes

    _scheduler.add_job(
        process_pending_events,
        "interval",
        minutes=interval_minutes,
        id="process_pending_events",
        max_instances=1,  # Prevent overlapping executions
        coalesce=True,    # Combine missed executions
        misfire_grace_time=30  # Allow 30 seconds grace
    )

    _scheduler.start()
    logger.info(f"Started scheduler (interval: {interval_minutes} minutes)")


def stop_scheduler():
    """
    Stop the background scheduler gracefully.
    """
    global _scheduler

    if _scheduler is not None:
        _scheduler.shutdown(wait=True)
        _scheduler = None
        logger.info("Stopped process backlog polling scheduler")


def mark_manual_run_start():
    """
    Mark the scheduler as having started a manual run.
    This is used when the manual trigger route invokes the async
    processing function directly (bypassing the APScheduler wrapper).
    """
    try:
        _scheduler_stats["last_run"] = datetime.now()
        _scheduler_stats["total_runs"] += 1
        _scheduler_stats["is_running"] = True
    except Exception as e:
        logger.debug(f"Failed to mark manual run start: {e}")


def mark_manual_run_end(success: bool, files_processed: int = 0, error_message: str | None = None):
    """
    Mark the scheduler run as completed (used by manual trigger).

    Args:
        success: whether the run succeeded
        files_processed: number of files successfully processed
        error_message: optional error message on failure
    """
    try:
        _scheduler_stats["is_running"] = False
        if success:
            _scheduler_stats["last_successful_run"] = datetime.now()
            _scheduler_stats["successful_runs"] += 1
            _scheduler_stats["files_processed"] += files_processed
            _scheduler_stats["last_error"] = None
        else:
            _scheduler_stats["failed_runs"] += 1
            _scheduler_stats["last_error"] = error_message
    except Exception as e:
        logger.debug(f"Failed to mark manual run end: {e}")


def get_scheduler_health():
    """
    Get scheduler health status and metrics.
    """
    # Basic scheduler status
    is_running = _scheduler is not None and _scheduler.running

    # Calculate additional metrics
    success_rate = 0
    if _scheduler_stats["total_runs"] > 0:
        success_rate = (
            _scheduler_stats["successful_runs"]
            / _scheduler_stats["total_runs"]
        ) * 100

    # Check if scheduler is stuck (no recent runs)
    last_run_age = None
    is_stale = False
    if _scheduler_stats["last_run"]:
        last_run_age = (
            datetime.now() - _scheduler_stats["last_run"]
        ).total_seconds()
        # Consider stale if no run in last 2 intervals
        expected_interval_seconds = (
            settings.scheduler_interval_minutes * 60 * 2
        )
        is_stale = last_run_age > expected_interval_seconds

    # Get queue size
    queue_status = get_pending_queue_size()

    # Precompute long values for readability
    is_healthy = (
        is_running and not is_stale and not _scheduler_stats["is_running"]
    )
    last_run_str = (
        _scheduler_stats["last_run"].isoformat()
        if _scheduler_stats["last_run"]
        else None
    )
    last_successful_run_str = (
        _scheduler_stats["last_successful_run"].isoformat()
        if _scheduler_stats["last_successful_run"]
        else None
    )
    last_run_age_sec = round(last_run_age) if last_run_age else None

    health_status = {
        "scheduler_running": is_running,
        "scheduler_healthy": is_healthy,
        "is_currently_processing": _scheduler_stats["is_running"],
        "is_stale": is_stale,
        "stats": {
            "total_runs": _scheduler_stats["total_runs"],
            "successful_runs": _scheduler_stats["successful_runs"],
            "failed_runs": _scheduler_stats["failed_runs"],
            "success_rate_percent": round(success_rate, 1),
            "total_files_processed": _scheduler_stats["files_processed"],
            "last_run": last_run_str,
            "last_successful_run": last_successful_run_str,
            "last_run_age_seconds": last_run_age_sec,
            "last_error": _scheduler_stats["last_error"],
        },
        "queue": {
            "pending_files": queue_status["pending"],
            "failed_files": queue_status["failed"],
            "canceled_files": queue_status.get("canceled", 0),
            "successful_files": queue_status["success"],
            "total_files": queue_status["total"],
            "max_files_per_run": settings.scheduler_max_files_per_run,
            "interval_minutes": settings.scheduler_interval_minutes,
        },
        "config": {
            "interval_minutes": settings.scheduler_interval_minutes,
            "max_files_per_run": settings.scheduler_max_files_per_run,
            "max_concurrent": settings.scheduler_max_concurrent,
        },
    }

    return health_status


def get_pending_queue_size():
    """
    Get the number of queued items in the backlog for extraction.
    Returns dict with pending, failed, canceled, success, and total counts.
    """
    try:
        with database.get_session() as session:
            # Count queued items
            pending_count = session.execute(
                select(func.count(ProcessBacklog.id)).where(
                    ProcessBacklog.status == 'QUEUED',
                    ProcessBacklog.process_type == 0
                )
            ).scalar() or 0

            # Count failed items
            failed_count = session.execute(
                select(func.count(ProcessBacklog.id)).where(
                    ProcessBacklog.status == 'FAILED',
                    ProcessBacklog.process_type == 0
                )
            ).scalar() or 0

            # Count cancelled items
            canceled_count = session.execute(
                select(func.count(ProcessBacklog.id)).where(
                    ProcessBacklog.status == 'CANCELLED',
                    ProcessBacklog.process_type == 0
                )
            ).scalar() or 0

            # Count succeeded items
            success_count = session.execute(
                select(func.count(ProcessBacklog.id)).where(
                    ProcessBacklog.status == 'SUCCEEDED',
                    ProcessBacklog.process_type == 0
                )
            ).scalar() or 0

            return {
                "pending": pending_count,
                "failed": failed_count,
                "canceled": canceled_count,
                "success": success_count,
                "total": (pending_count + failed_count +
                          canceled_count + success_count)
            }
    except Exception as e:
        logger.error(f"Error getting backlog status: {e}")
        return {
            "pending": -1, "failed": -1, "canceled": -1,
            "success": -1, "total": -1
        }


def reset_scheduler_stats():
    """
    Reset scheduler statistics. Useful for testing or maintenance.
    """
    global _scheduler_stats

    _scheduler_stats = {
        "last_run": None,
        "last_successful_run": None,
        "total_runs": 0,
        "successful_runs": 0,
        "failed_runs": 0,
        "files_processed": 0,
        "last_error": None,
        "is_running": False
    }
    logger.info("Scheduler statistics reset")
