import time
import logging
from typing import Optional
from pydantic import ValidationError

from models.extraction import CVExtractionResult
from models.logging import calculate_field_metrics, FieldsExtracted

logger = logging.getLogger(__name__)


class ValidationService:

    async def validate_and_normalize(self, raw_data: dict) -> tuple[Optional[CVExtractionResult], Optional[FieldsExtracted], int]:
        """
        Validate and normalize extracted CV data.
        Returns: (validated_result, field_metrics, validation_duration_ms)
        """
        start_time = time.time()

        try:
            validated_result = CVExtractionResult(**raw_data)

            field_metrics = calculate_field_metrics(raw_data)

            validation_duration_ms = int((time.time() - start_time) * 1000)

            logger.info(
                f"Validation successful. Field completion rate: {field_metrics.field_completion_rate}")
            return validated_result, field_metrics, validation_duration_ms

        except ValidationError as e:
            validation_duration_ms = int((time.time() - start_time) * 1000)
            logger.error(f"Validation error: {e}")

            try:
                cleaned_data = self._clean_invalid_data(raw_data, e)
                validated_result = CVExtractionResult(**cleaned_data)
                field_metrics = calculate_field_metrics(cleaned_data)

                logger.warning(
                    f"Partial validation successful after cleaning. Field completion rate: {field_metrics.field_completion_rate}")
                return validated_result, field_metrics, validation_duration_ms

            except Exception as cleanup_error:
                logger.error(
                    f"Failed to create partial result: {cleanup_error}")
                return None, None, validation_duration_ms

        except Exception as e:
            validation_duration_ms = int((time.time() - start_time) * 1000)
            logger.error(f"Unexpected validation error: {e}")
            return None, None, validation_duration_ms

    def _clean_invalid_data(self, raw_data: dict, validation_error: ValidationError) -> dict:
        """Clean invalid data based on validation errors."""
        cleaned_data = raw_data.copy()

        error_fields = set()
        for error in validation_error.errors():
            if error['loc']:
                field_name = error['loc'][0]
                error_fields.add(field_name)

        for field in error_fields:
            if field in cleaned_data:
                field_value = cleaned_data[field]

                if field == 'email' and field_value and '@' not in str(field_value):
                    cleaned_data[field] = None
                elif field in ['education', 'experience', 'skills', 'languages', 'social_links',
                               'certifications', 'achievements', 'trainings', 'interests']:
                    if not isinstance(field_value, list):
                        cleaned_data[field] = []
                    else:
                        cleaned_data[field] = self._clean_array_field(
                            field_value, field)
                else:
                    cleaned_data[field] = None

        return cleaned_data

    def _clean_array_field(self, field_value: list, field_name: str) -> list:
        """Clean array field values."""
        cleaned_array = []

        for item in field_value:
            if field_name in ['education', 'experience']:
                if isinstance(item, dict):
                    cleaned_array.append(item)
            elif field_name in ['languages', 'social_links', 'certifications']:
                if isinstance(item, dict):
                    cleaned_array.append(item)
            elif field_name in ['skills', 'achievements', 'trainings', 'interests']:
                if isinstance(item, str) and item.strip():
                    cleaned_array.append(item.strip())
                elif item is not None:
                    str_item = str(item).strip()
                    if str_item:
                        cleaned_array.append(str_item)

        return cleaned_array


validation_service = ValidationService()
