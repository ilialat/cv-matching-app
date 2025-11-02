from pydantic import BaseModel, Field
from typing import Optional, List
from models.extraction import CVExtractionResult


class MatchRequest(BaseModel):
    cv_files: List[str]
    vacancy_text: str


class MatchingBreakdown(BaseModel):

    education: int = Field(..., ge=0, le=100,
                           description="Education match score (0-100)")
    experience: int = Field(..., ge=0, le=100,
                            description="Experience match score (0-100)")
    tenure: int = Field(..., ge=0, le=100,
                        description="Tenure match score (0-100)")
    languages: int = Field(..., ge=0, le=100,
                           description="Languages match score (0-100)")
    soft_skills: int = Field(..., ge=0, le=100,
                             description="Soft skills match score (0-100)")
    hard_skills: int = Field(..., ge=0, le=100,
                             description="Hard skills match score (0-100)")
    location: int = Field(..., ge=0, le=100,
                          description="Location match score (0-100)")
    salary: int = Field(..., ge=0, le=100,
                        description="Salary expectation match score (0-100)")


class CVJobMatchResponse(BaseModel):
    breakdown: MatchingBreakdown
    candidate: CVExtractionResult
    vacancy_text: str
    reasoning: Optional[str] = None
    operation_id: Optional[str] = None
    processing_time_ms: Optional[int] = None
    is_scanned: bool = False
    cached: bool = False


class MatchingResult(BaseModel):
    """Raw matching result from LLM before validation"""
    breakdown: MatchingBreakdown
    reasoning: Optional[str] = None
