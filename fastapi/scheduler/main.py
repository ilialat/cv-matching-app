import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI

from core.config import settings
from api.routes import router
from services.database import database
from services.scheduler import start_scheduler, stop_scheduler

logging.basicConfig(
    level=logging.INFO if settings.verbose else logging.WARNING,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)

logger = logging.getLogger("scheduler")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager for scheduler service."""
    logger.info("Starting CV Processing Scheduler Service...")
    logger.info(f"Database URL: {settings.database_url}")
    logger.info(f"Storage path: {settings.storage_path}")
    logger.info(
        f"Scheduler interval: {settings.scheduler_interval_minutes} minutes"
    )
    logger.info(f"Max files per run: {settings.scheduler_max_files_per_run}")
    logger.info(f"Max concurrent: {settings.scheduler_max_concurrent}")

    # Start the scheduler
    start_scheduler()

    yield

    logger.info("Shutting down CV Processing Scheduler Service...")
    stop_scheduler()
    database.close()


app = FastAPI(
    title="CV Processing Scheduler Service",
    description=(
        "Background scheduler for processing CV extraction and matching tasks"
    ),
    version="1.0.0",
    lifespan=lifespan
)

app.include_router(router, prefix="/api/v1")


@app.get("/")
async def root():
    """Root endpoint."""
    return {
        "message": "CV Processing Scheduler Service",
        "version": "1.0.0",
        "docs": "/docs",
        "health": "/api/v1/health"
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8001,
        reload=True if settings.verbose else False
    )
