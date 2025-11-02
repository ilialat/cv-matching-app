from pydantic import BaseModel
from typing import Optional
from datetime import datetime


class SchedulerStats(BaseModel):
    last_run: Optional[datetime] = None
    last_successful_run: Optional[datetime] = None
    total_runs: int = 0
    successful_runs: int = 0
    failed_runs: int = 0
    files_processed: int = 0
    last_error: Optional[str] = None
    is_running: bool = False


class SchedulerHealth(BaseModel):
    scheduler_healthy: bool
    scheduler_running: bool
    pending_files_count: int
    stats: SchedulerStats
    last_check: datetime
