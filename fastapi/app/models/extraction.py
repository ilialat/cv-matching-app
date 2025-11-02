from pydantic import BaseModel, Field, validator
from typing import Optional, List
from datetime import datetime


class ExtractRequest(BaseModel):
    files: List[str]


class Education(BaseModel):
    institution: Optional[str] = None
    degree: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    description: Optional[str] = None


class Experience(BaseModel):
    company: Optional[str] = None
    title: Optional[str] = None
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    description: Optional[str] = None


class Language(BaseModel):
    name: Optional[str] = None
    level: Optional[str] = None


class SocialLink(BaseModel):
    platform: Optional[str] = None
    url: Optional[str] = None


class Certification(BaseModel):
    title: Optional[str] = None
    org: Optional[str] = None
    date: Optional[str] = None


class CVExtractionResult(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    birth_date: Optional[str] = None
    nationality: Optional[str] = None
    profession: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    address: Optional[str] = None
    education: List[Education] = Field(default_factory=list)
    experience: List[Experience] = Field(default_factory=list)
    skills: List[str] = Field(default_factory=list)
    languages: List[Language] = Field(default_factory=list)
    social_links: List[SocialLink] = Field(default_factory=list)
    certifications: List[Certification] = Field(default_factory=list)
    achievements: List[str] = Field(default_factory=list)
    trainings: List[str] = Field(default_factory=list)
    interests: List[str] = Field(default_factory=list)
    photo: Optional[str] = None
    about_me: Optional[str] = None
    full_text: Optional[str] = None
    location: Optional[str] = None

    @validator('email')
    def validate_email(cls, v):
        if v and '@' not in v:
            return None
        return v


class CVExtractionResponse(BaseModel):
    cached: bool
    fields: CVExtractionResult
    is_scanned: bool
    operation_id: Optional[str] = None
    processing_time_ms: Optional[int] = None


class FileInfo(BaseModel):
    original_filename: str
    file_format: str
    file_size_bytes: int
    checksum: str
    is_scanned: bool = False


class CVExtractionDocument(BaseModel):
    checksum: str
    extraction_result: CVExtractionResult
    operation_ids: List[str] = Field(default_factory=list)
    file_info: FileInfo
    created_at: datetime
    updated_at: datetime
