from pydantic import BaseModel, Field, validator
from typing import Optional, List
from datetime import datetime


class ProcessRequest(BaseModel):
    system_name: str = Field(..., min_length=1, max_length=255)
    system_id: int = Field(..., ge=1)
    process_type: int = Field(..., ge=0, le=1)  # 0=extract, 1=extract+match
    extract_callback: str = Field(..., min_length=1, max_length=500)
    matching_callback: Optional[str] = Field(None, max_length=500)
    files: List[str] = Field(..., min_items=1, max_items=10)

    vacancy: Optional[str] = None
    date: datetime
    hash: str = Field(..., min_length=64, max_length=64)  # SHA256 hash

    @validator('files')
    def validate_files(cls, v):
        """Validate that all files have valid names"""
        if not v:
            raise ValueError('At least one file is required')
        for file in v:
            if not file or not file.strip():
                raise ValueError('File names cannot be empty')
            if len(file.strip()) < 1:
                raise ValueError(
                    'File names must be at least 1 character long'
                )
        return [file.strip() for file in v]

    @validator('matching_callback')
    def validate_matching_callback_for_matching(cls, v, values):
        """matching_callback is required when process_type=1 (extract+match)"""
        if values.get('process_type') == 1 and not v:
            raise ValueError(
                'matching_callback is required when process_type=1'
            )
        return v

    @validator('vacancy')
    def validate_vacancy_for_matching(cls, v, values):
        """vacancy is required when process_type=1 (extract+match)"""
        if values.get('process_type') == 1 and not v:
            raise ValueError('vacancy is required when process_type=1')
        return v


class ProcessQueueResponse(BaseModel):
    success: bool
    process_id: str
    status: str = "QUEUED"
