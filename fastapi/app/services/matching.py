import json
import time
import logging
from typing import Tuple, Optional
from core.prompts_matching import get_current_matching_prompt, get_matching_prompt_version
from models.matching import MatchingResult, MatchingBreakdown
from models.extraction import CVExtractionResult
from models.logging import BedrockUsage
from services.bedrock import bedrock_service
from core.config import settings

logger = logging.getLogger(__name__)


class MatchingService:

    async def match_cv_to_job(
        self,
        candidate_data: CVExtractionResult,

        vacancy_text: str
    ) -> Tuple[Optional[MatchingResult], Optional[BedrockUsage], Optional[str], int]:
        """
        Match CV data to job description using Bedrock Claude.
        Returns: (matching_result, usage_info, error_message, duration_ms)
        """
        start_time = time.time()

        try:
            matching_prompt = self._prepare_matching_prompt(
                candidate_data, vacancy_text)

            conversation = [
                {
                    "role": "user",
                    "content": [{"text": matching_prompt}]
                }
            ]

            logger.info(f"Bedrock Matching API Request Details:")
            logger.info(f"  Model ID: {bedrock_service.model_id}")
            logger.info(
                f"  Matching prompt version: {get_matching_prompt_version()}")
            logger.info(f"  Prompt length: {len(matching_prompt)} characters")
            logger.info(
                f"  Vacancy text length: {len(vacancy_text)} characters")
            logger.info("Sending matching request to Bedrock...")
            response = bedrock_service.client.converse(
                modelId=bedrock_service.model_id,
                messages=conversation,
                inferenceConfig={
                    "maxTokens": 2000,
                    "temperature": 0.0
                }
            )

            duration_ms = int((time.time() - start_time) * 1000)
            logger.info(
                f"Bedrock matching API call completed in {duration_ms}ms")

            response_text = response["output"]["message"]["content"][0]["text"]
            logger.info(
                f"Raw matching response text length: {len(response_text)} characters")
            logger.info(
                f"Raw matching response text (first 500 chars): {response_text[:500]}")

            usage_info = bedrock_service._parse_usage_info(response)
            logger.info(
                f"Token usage: {usage_info.input_tokens} input, {usage_info.output_tokens} output, {usage_info.total_tokens} total")

            try:
                matching_data = json.loads(response_text)
                logger.info(f"Successfully parsed JSON matching response")

                matching_result = self._validate_matching_result(matching_data)
                if matching_result:
                    return matching_result, usage_info, None, duration_ms
                else:
                    error_msg = "Invalid matching result structure"
                    logger.error(error_msg)
                    return None, usage_info, error_msg, duration_ms

            except json.JSONDecodeError:
                logger.info(
                    "Direct JSON parsing failed, attempting to extract from markdown code blocks...")
                json_content = bedrock_service._extract_json_from_markdown(
                    response_text)
                if json_content:
                    try:
                        matching_data = json.loads(json_content)
                        logger.info(f"Successfully parsed JSON from markdown")

                        matching_result = self._validate_matching_result(
                            matching_data)
                        if matching_result:
                            return matching_result, usage_info, None, duration_ms
                        else:
                            error_msg = "Invalid matching result structure from markdown"
                            logger.error(error_msg)
                            return None, usage_info, error_msg, duration_ms

                    except json.JSONDecodeError as e:
                        error_msg = f"Invalid JSON content extracted from markdown: {str(e)}"
                        logger.error(error_msg)
                        return None, usage_info, error_msg, duration_ms
                else:
                    error_msg = f"Could not extract JSON from matching response text"
                    logger.error(error_msg)
                    return None, usage_info, error_msg, duration_ms

        except Exception as e:
            duration_ms = int((time.time() - start_time) * 1000)
            error_msg = f"Unexpected error during matching: {str(e)}"
            logger.error(error_msg)
            logger.error(f"Exception type: {type(e).__name__}")
            return None, None, error_msg, duration_ms

    def _prepare_matching_prompt(self, candidate_data: CVExtractionResult, vacancy_text: str) -> str:
        """Prepare the matching prompt with candidate data and job description."""
        base_prompt = get_current_matching_prompt()

        candidate_json = json.dumps(
            candidate_data.model_dump(), indent=2, ensure_ascii=False)

        full_prompt = f"""{base_prompt}

CANDIDATE DATA:
{candidate_json}

JOB DESCRIPTION:
{vacancy_text}

Now analyze and provide the matching scores in the required JSON format."""

        return full_prompt

    def _validate_matching_result(self, matching_data: dict) -> Optional[MatchingResult]:
        """Validate and create MatchingResult from raw matching data."""
        try:
            if "breakdown" not in matching_data:
                logger.error("Missing required fields in matching result")
                return None

            breakdown_data = matching_data["breakdown"]
            required_breakdown_fields = [
                "education", "experience", "tenure", "languages",
                "soft_skills", "hard_skills", "location", "salary"
            ]

            for field in required_breakdown_fields:
                if field not in breakdown_data:
                    logger.error(f"Missing breakdown field: {field}")
                    return None

                score = breakdown_data[field]
                if not isinstance(score, int) or score < 0 or score > 100:
                    logger.error(f"Invalid score for {field}: {score}")
                    return None

            breakdown = MatchingBreakdown(
                education=breakdown_data["education"],
                experience=breakdown_data["experience"],
                tenure=breakdown_data["tenure"],
                languages=breakdown_data["languages"],
                soft_skills=breakdown_data["soft_skills"],
                hard_skills=breakdown_data["hard_skills"],
                location=breakdown_data["location"],
                salary=breakdown_data["salary"]
            )

            matching_result = MatchingResult(
                breakdown=breakdown,
                reasoning=matching_data.get("reasoning")
            )

            logger.info(
                f"Successfully validated matching result")
            return matching_result

        except Exception as e:
            logger.error(f"Error validating matching result: {e}")
            return None

    async def match_with_retry(
        self,
        candidate_data: CVExtractionResult,
        vacancy_text: str
    ) -> Tuple[Optional[MatchingResult], list, Optional[str]]:
        """
        Match CV to job with retry logic.
        Returns: (matching_result, usage_logs, final_error_message)
        """
        usage_logs = []
        last_error = None
        retries = settings.matching_retries

        for attempt in range(retries + 1):
            logger.info(f"Matching attempt {attempt + 1}/{retries + 1}")

            matching_result, usage_info, error_msg, duration_ms = await self.match_cv_to_job(
                candidate_data, vacancy_text
            )

            usage_logs.append({
                "attempt": attempt + 1,
                "usage": usage_info,
                "error": error_msg,
                "duration_ms": duration_ms
            })

            if matching_result is not None:
                logger.info(f"Matching successful on attempt {attempt + 1}")
                return matching_result, usage_logs, None

            last_error = error_msg

            if attempt < retries:
                logger.warning(
                    f"Matching attempt {attempt + 1} failed, retrying...")
                time.sleep(1 * (attempt + 1))

        logger.error(f"All matching attempts failed. Last error: {last_error}")
        return None, usage_logs, last_error


matching_service = MatchingService()
