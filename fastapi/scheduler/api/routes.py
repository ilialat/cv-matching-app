import logging
from datetime import datetime
from fastapi import APIRouter
from fastapi.responses import JSONResponse

from services.scheduler import (
    get_scheduler_health,
    reset_scheduler_stats,
    _process_pending_events_async,
    mark_manual_run_start,
    mark_manual_run_end
)

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/health")
async def health_check():
    """Health check endpoint for scheduler service."""
    try:
        scheduler_health = get_scheduler_health()

        # Determine overall health status
        is_healthy = scheduler_health.get("scheduler_healthy", False)

        return JSONResponse(
            status_code=200 if is_healthy else 503,
            content={
                "status": "healthy" if is_healthy else "unhealthy",
                "service": "scheduler",
                "scheduler": scheduler_health
            }
        )
    except Exception as e:
        logger.error(f"Health check failed: {e}")
        return JSONResponse(
            status_code=503,
            content={
                "status": "unhealthy",
                "service": "scheduler",
                "error": str(e)
            }
        )


@router.get("/status")
async def get_status():
    """Get detailed scheduler status."""
    return get_scheduler_health()


@router.post("/trigger")
async def trigger_manual_processing():
    """Manually trigger scheduler processing immediately."""
    try:
        logger.info("Manual trigger requested")

        # Mark manual run started so health reflects activity
        mark_manual_run_start()

        files_processed = await _process_pending_events_async()

        # Mark manual run end (success)
        mark_manual_run_end(success=True, files_processed=files_processed)

        return {
            "status": "success",
            "message": "Manual processing completed",
            "files_processed": files_processed,
            "timestamp": datetime.utcnow().isoformat()
        }
    except Exception as e:
        logger.error(f"Error during manual trigger: {e}")
        # Mark manual run end (failure)
        try:
            mark_manual_run_end(success=False, error_message=str(e))
        except Exception:
            pass
        return JSONResponse(
            status_code=500,
            content={
                "status": "error",
                "message": str(e),
                "timestamp": datetime.utcnow().isoformat()
            }
        )


@router.post("/reset-stats")
async def reset_statistics():
    """Reset scheduler statistics."""
    try:
        reset_scheduler_stats()
        logger.info("Scheduler statistics reset")

        return {
            "status": "success",
            "message": "Scheduler statistics reset successfully",
            "timestamp": datetime.utcnow().isoformat()
        }
    except Exception as e:
        logger.error(f"Error resetting scheduler stats: {e}")
        return JSONResponse(
            status_code=500,
            content={
                "status": "error",
                "message": str(e),
                "timestamp": datetime.utcnow().isoformat()
            }
        )
