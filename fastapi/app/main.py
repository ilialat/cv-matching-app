import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI

from core.config import settings
from api.routes import router
from services.database import database
from fastapi.middleware.cors import CORSMiddleware

import sentry_sdk
from sentry_sdk.integrations.fastapi import FastApiIntegration
from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration
from sentry_sdk.integrations.logging import LoggingIntegration

if settings.sentry_dsn:
    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        integrations=[
            FastApiIntegration(),
            SqlalchemyIntegration(),
            LoggingIntegration(
                level=logging.INFO,        
                event_level=logging.ERROR  
            ),
        ],
        traces_sample_rate=1.0,
        environment=settings.environment,
        release="cv-processor@1.0.0",
    )
    print("Sentry initialized successfully")
else:
    print("Sentry DSN not configured - skipping Sentry initialization")

logging.basicConfig(
    level=logging.INFO if settings.verbose else logging.WARNING,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)

logger = logging.getLogger("cv-processor")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan manager."""
    logger.info("Starting CV Extraction API...")
    logger.info(f"Database URL: {settings.database_url}")
    logger.info(f"Storage path: {settings.storage_path}")
    logger.info(f"Bedrock model: {settings.bedrock_model_id}")

    yield

    logger.info("Shutting down CV Extraction API...")
    database.close()


app = FastAPI(
    title="CV Data Extraction API",
    description=(
        "Extract structured data from CV/Resume files using AWS Bedrock Claude"
    ),
    version="1.0.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router, prefix="/api/v1")


@app.get("/")
async def root():
    """Root endpoint."""
    return {
        "message": "CV Data Extraction API",
        "version": "1.0.0",
        "docs": "/docs",
        "health": "/api/v1/health"
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        reload=True if settings.verbose else False
    )
