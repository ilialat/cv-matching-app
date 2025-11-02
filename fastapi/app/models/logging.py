from pydantic import BaseModel, Field
from typing import Optional, List
from datetime import datetime


class BedrockUsage(BaseModel):
    input_tokens: int
    output_tokens: int
    total_tokens: int
    model_id: str
    
    model_config = {"protected_namespaces": ()}


class FieldsExtracted(BaseModel):
    total_fields: int = 21
    populated_fields: int
    empty_fields: int
    field_completion_rate: float
    populated_field_names: List[str]


class ProcessingTime(BaseModel):
    bedrock_call_duration_ms: int
    total_operation_duration_ms: int
    validation_duration_ms: int


class OperationLog(BaseModel):
    operation_id: str
    document_checksum: str
    timestamp: datetime
    operation_type: str = "cv_extraction"  # cv_extraction|cv_matching
    
    attempt_number: int
    is_final_attempt: bool
    max_retries: int 
    
    status: str  # success|failure|timeout
    error_message: Optional[str] = None
    
    bedrock_usage: Optional[BedrockUsage] = None
    
    prompt_version: str
    
    fields_extracted: Optional[FieldsExtracted] = None
    
    processing_time: Optional[ProcessingTime] = None
    
    file_info: dict
    
    estimated_cost_usd: Optional[float] = None
    
    cache_hit: bool = False


def calculate_bedrock_cost(usage: BedrockUsage) -> float:
    """
    Calculate estimated cost based on Bedrock pricing.
    Approximate pricing for Claude Sonnet:
    - Input tokens: ~$0.003 per 1K tokens
    - Output tokens: ~$0.015 per 1K tokens
    """
    input_cost = (usage.input_tokens / 1000) * 0.003
    output_cost = (usage.output_tokens / 1000) * 0.015
    return round(input_cost + output_cost, 6)


def calculate_field_metrics(extraction_result: dict) -> FieldsExtracted:
    """Calculate field extraction completion metrics."""
    populated_fields = []
    
    for field_name, value in extraction_result.items():
        if value is not None:
            if isinstance(value, list) and len(value) > 0:
                populated_fields.append(field_name)
            elif isinstance(value, str) and value.strip():
                populated_fields.append(field_name)
            elif not isinstance(value, (list, str)):
                populated_fields.append(field_name)
    
    populated_count = len(populated_fields)
    empty_count = 21 - populated_count
    completion_rate = populated_count / 21
    
    return FieldsExtracted(
        populated_fields=populated_count,
        empty_fields=empty_count,
        field_completion_rate=round(completion_rate, 3),
        populated_field_names=populated_fields
    )
