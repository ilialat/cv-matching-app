import boto3
import json
import time
import base64
import logging
import asyncio
import re
from typing import Tuple, Optional, Any, Callable
from botocore.exceptions import ClientError
from botocore.config import Config
from utils.helpers import (
    fix_json_errors,
    is_scanned_pdf,
)
from core.config import settings
from core.prompts_extracting import get_current_prompt
from models.logging import BedrockUsage

logger = logging.getLogger(__name__)

# Constants
THROTTLING_ERROR_CODES = {
    "ThrottlingException",
    "Throttling",
    "TooManyRequestsException",
}

BEDROCK_API_VERSION = "bedrock-2023-05-31"
PDF_MEDIA_TYPE = "application/pdf"
JSON_MEDIA_TYPE = "application/json"

# Image format mapping for Bedrock
IMAGE_FORMAT_MAP = {
    "jpg": "jpeg",
    "jpeg": "jpeg",
    "png": "png",
    "gif": "gif",
    "webp": "webp",
    # MIME aliases
    "image/jpg": "jpeg",
    "image/jpeg": "jpeg",
    "image/png": "png",
    "image/gif": "gif",
    "image/webp": "webp",
}


class BedrockService:

    def __init__(self):
        self.config = Config(
            read_timeout=settings.bedrock_read_timeout,
            connect_timeout=settings.bedrock_connect_timeout,
        )

        self.client = boto3.client(
            "bedrock-runtime",
            region_name=settings.aws_region,
            aws_access_key_id=settings.aws_access_key,
            aws_secret_access_key=settings.aws_secret_access_key,
            config=self.config
        )
        self.model_id = settings.bedrock_model_id

        logger.info("Bedrock client configured with:")
        logger.info(
            f"  Read timeout: {settings.bedrock_read_timeout} seconds")
        logger.info(
            f"  Connect timeout: {settings.bedrock_connect_timeout} seconds")

    def _log_request_details(
        self,
        *,
        file_format: Optional[str] = None,
        filename: Optional[str] = None,
        file_bytes: Optional[bytes] = None,
        normalized_image_format: Optional[str] = None,
        is_scanned_pdf: bool = False
    ):
        """Log common request details."""
        logger.info("Bedrock API Request Details:")
        logger.info(f"  Model ID: {self.model_id}")

        if file_format:
            logger.info(f"  File format: {file_format}")
        if normalized_image_format:
            logger.info(
                "  Normalized image format for Bedrock: %s",
                normalized_image_format,
            )
        if filename:
            logger.info(f"  Filename: {filename}")
        if file_bytes:
            logger.info(f"  File size: {len(file_bytes)} bytes")

        logger.info(f"  Max tokens: {settings.bedrock_max_tokens}")
        logger.info(f"  Temperature: {settings.bedrock_temperature}")
        logger.info(f"  Prompt length: {len(get_current_prompt())} characters")

        if is_scanned_pdf:
            logger.info("  Using invoke_model API for scanned PDF")

    def _build_request_content(
        self,
        file_bytes: bytes,
        file_format: str,
        normalized_image_format: Optional[str] = None,
        is_base64: bool = False,
        filename: Optional[str] = None
    ) -> list:
        """Build request content for Bedrock APIs."""
        content = [{"text": get_current_prompt()}]

        if normalized_image_format:
            content.append({
                "image": {
                    "format": normalized_image_format,
                    "source": {"bytes": file_bytes}
                }
            })
        elif is_base64:

            content.append({
                "document": {
                    "source": {
                        "type": "base64",
                        "media_type": PDF_MEDIA_TYPE,
                        "data": base64.b64encode(file_bytes).decode('utf-8')
                    }
                }
            })
        else:
            content.append({
                "document": {
                    "format": file_format,
                    "name": filename,
                    "source": {"bytes": file_bytes}
                }
            })
        return content

    def _get_retry_after(self, e: ClientError) -> Optional[float]:
        """Extract retry-after value from response headers."""
        try:
            headers = (
                e.response.get("ResponseMetadata", {})
                .get("HTTPHeaders", {})
            )
            ra = headers.get("retry-after")
            return float(ra) if ra is not None else None
        except Exception:
            return None

    def _call_with_backoff(
        self,
        api_func: Callable,
        *args: Any,
        internal_retries: int = 4,
        base_delay: float = 1.0,
        **kwargs: Any
    ):
        """Generic backoff wrapper for Bedrock API calls."""
        attempt = 0
        delay = base_delay
        while True:
            try:
                return api_func(*args, **kwargs)
            except ClientError as e:
                err = (
                    e.response.get("Error", {})
                    if hasattr(e, "response") else {}
                )
                code = err.get("Code")
                if code in THROTTLING_ERROR_CODES:
                    if attempt >= internal_retries:
                        raise

                    retry_after = self._get_retry_after(e)
                    sleep_for = retry_after if retry_after is not None else (
                        delay + 0.1  # Fixed jitter for deterministic behavior
                    )

                    logger.warning(
                        "Bedrock throttled (attempt %s/%s). Backoff %.2fs",
                        attempt + 1,
                        internal_retries + 1,
                        sleep_for,
                    )
                    time.sleep(sleep_for)
                    attempt += 1
                    delay *= 2
                    continue
                raise

    def _handle_api_error(
        self,
        e: Exception,
        start_time: float,
        api_type: str = "Bedrock converse",
        is_scanned: bool = False
    ) -> Tuple[None, None, str, int, bool]:
        """Handle API errors and format the response."""
        duration_ms = int((time.time() - start_time) * 1000)
        if isinstance(e, ClientError):
            error_msg = f"{api_type} API error: {str(e)}"
            logger.error(error_msg)
            logger.error(f"ClientError details: {e.response}")
        else:
            error_msg = f"Unexpected error during {api_type} call: {str(e)}"
            logger.error(error_msg)
            logger.error(f"Exception type: {type(e).__name__}")
        return None, None, error_msg, duration_ms, is_scanned

    def _parse_json_response(
        self,
        response_text: str,
        usage_info: BedrockUsage,
        duration_ms: int,
        is_scanned: bool = False
    ) -> Tuple[Optional[dict], Optional[BedrockUsage], Optional[str], int, bool]:
        """Parse JSON response from Bedrock APIs."""
        try:
            extracted_data = json.loads(response_text)
            logger.info(
                "Successfully parsed JSON with %d fields",
                len(extracted_data),
            )
            logger.info(
                "Extracted fields: %s",
                list(extracted_data.keys()),
            )
            return extracted_data, usage_info, None, duration_ms, is_scanned
        except json.JSONDecodeError:
            logger.info(
                "Direct JSON parsing failed; trying markdown blocks..."
            )
            json_content = self._extract_json_from_markdown(response_text)
            if json_content:
                try:
                    json_content = fix_json_errors(json_content)
                    logger.info("Parsing JSON with fixed content...")

                    extracted_data = json.loads(json_content)
                    logger.info(
                        "Parsed JSON from markdown with %d fields",
                        len(extracted_data),
                    )
                    logger.info(
                        "Extracted fields: %s",
                        list(extracted_data.keys()),
                    )
                    return extracted_data, usage_info, None, duration_ms, is_scanned
                except json.JSONDecodeError as e:
                    error_msg = (
                        "Invalid JSON content extracted from markdown: %s"
                        % str(e)
                    )
                    logger.error(error_msg)
                    snippet = json_content[:500]
                    logger.error(
                        "Extracted JSON content head: %s...", snippet
                    )
                    return None, usage_info, error_msg, duration_ms, is_scanned
            else:
                error_msg = "Could not extract JSON from response text"
                logger.error(error_msg)
                resp_snippet = response_text[:500]
                logger.error(
                    "Failed to parse response text head: %s...",
                    resp_snippet,
                )
                return None, usage_info, error_msg, duration_ms, is_scanned

    def _parse_usage_info(
        self,
        response: dict,
        is_invoke_model: bool = False
    ) -> BedrockUsage:
        """Parse usage information from Bedrock response."""
        usage = response.get("usage", {})

        # Handle different key names between APIs
        input_key = "input_tokens" if is_invoke_model else "inputTokens"
        output_key = "output_tokens" if is_invoke_model else "outputTokens"

        input_tokens = usage.get(input_key, 0)
        output_tokens = usage.get(output_key, 0)
        total_tokens = input_tokens + output_tokens

        return BedrockUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            model_id=self.model_id
        )

    def _converse(
        self,
        messages,
        *,
        max_tokens: int,
        temperature: float,
    ):
        """Make a call to Bedrock Converse API."""
        inference_config = {
            "maxTokens": max_tokens,
            "temperature": temperature,
            "topP": settings.bedrock_top_p,
        }
        # Note: Claude doesn't support seed parameter

        return self._call_with_backoff(
            self.client.converse,
            modelId=self.model_id,
            messages=messages,
            inferenceConfig=inference_config,
        )

    def _invoke_model(self, body: str):
        """Make a call to Bedrock invoke_model API."""
        return self._call_with_backoff(
            self.client.invoke_model,
            modelId=self.model_id,
            body=body,
            contentType='application/json',
        )

    async def extract_cv_data(
        self,
        file_bytes: bytes,
        file_format: str,
        filename: str
    ) -> Tuple[Optional[dict], Optional[BedrockUsage], Optional[str], int, bool]:
        """
        Extract CV data using Bedrock Claude.
        Returns: (extracted_data, usage_info, error_message, duration_ms, is_scanned)
        """
        start_time = time.time()
        is_scanned = False

        try:
            # Normalize and validate file format
            fmt_in = (file_format or "").lower().strip()
            normalized_image_format = IMAGE_FORMAT_MAP.get(fmt_in)
            is_image = normalized_image_format is not None

            # Handle different file types
            if fmt_in == "pdf":
                is_scanned = is_scanned_pdf(file_bytes=file_bytes)
                logger.info(f"PDF scanned status: {is_scanned}")

                if is_scanned:
                    result = await self._handle_scanned_pdf(
                        file_bytes, filename, start_time
                    )
                    return result

            # Build content and prepare request
            content = self._build_request_content(
                file_bytes,
                file_format,
                normalized_image_format if is_image else None,
                filename=filename
            )

            # Log request details
            self._log_request_details(
                file_format=file_format,
                filename=filename,
                file_bytes=file_bytes,
                normalized_image_format=(
                    normalized_image_format if is_image else None
                )
            )

            # Make API request
            logger.info("Sending request to Bedrock...")
            loop = asyncio.get_event_loop()
            response = await loop.run_in_executor(
                None,
                lambda: self._converse(
                    [{"role": "user", "content": content}],
                    max_tokens=settings.bedrock_max_tokens,
                    temperature=settings.bedrock_temperature,
                )
            )

            duration_ms = int((time.time() - start_time) * 1000)
            logger.info(f"Bedrock API call completed in {duration_ms}ms")

            # Log response structure
            if "output" in response:
                logger.info(
                    f"  Output keys: {list(response['output'].keys())}")
                if "message" in response["output"]:
                    msg = response["output"]["message"]
                    logger.info(f"  Message keys: {list(msg.keys())}")
                    if "content" in msg:
                        logger.info(
                            f"  Content length: {len(msg['content'])}"
                        )

            response_text = response["output"]["message"]["content"][0]["text"]
            logger.info(
                f"Raw response text length: {len(response_text)} characters"
            )

            usage_info = self._parse_usage_info(response)
            result = self._parse_json_response(
                response_text, usage_info, duration_ms, is_scanned)
            return result

        except (ClientError, Exception) as e:
            error_result = self._handle_api_error(
                e, start_time, is_scanned=is_scanned)
            return error_result

    async def _handle_scanned_pdf(
        self,
        file_bytes: bytes,
        filename: str,
        start_time: float
    ) -> Tuple[Optional[dict], Optional[BedrockUsage], Optional[str], int, bool]:
        """
        Handle scanned PDF files using invoke_model API.
        Converts PDF to base64 and sends as document data.
        Returns: (extracted_data, usage_info, error_message, duration_ms, is_scanned)
        """
        try:
            # Create content blocks with prompt text
            content_blocks = [
                {"type": "text", "text": get_current_prompt()}
            ]

            # Add PDF document with proper media type
            content_blocks.append({
                "type": "document",
                "source": {
                    "type": "base64",
                    "media_type": PDF_MEDIA_TYPE,
                    "data": base64.b64encode(file_bytes).decode('utf-8')
                }
            })

            # Prepare request body
            request_body = {
                "anthropic_version": BEDROCK_API_VERSION,
                "max_tokens": settings.bedrock_max_tokens,
                "temperature": settings.bedrock_temperature,
                "top_p": settings.bedrock_top_p,
                "messages": [
                    {
                        "role": "user",
                        "content": content_blocks
                    }
                ]
            }

            # Log request details
            self._log_request_details(
                filename=filename,
                file_bytes=file_bytes,
                is_scanned_pdf=True
            )

            # Make API request
            loop = asyncio.get_event_loop()
            response = await loop.run_in_executor(
                None,
                lambda: self._invoke_model(json.dumps(request_body))
            )

            duration_ms = int((time.time() - start_time) * 1000)

            # Parse response
            response_body = json.loads(response['body'].read())
            logger.info("Bedrock invoke_model Response Structure:")
            logger.info(f"  Response body keys: {list(response_body.keys())}")

            if not ('content' in response_body and response_body['content']):
                error_msg = "No content found in invoke_model response"
                logger.error(error_msg)
                return None, None, error_msg, duration_ms

            response_text = response_body['content'][0]['text']
            logger.info(
                f"Raw response text length: {len(response_text)} characters"
            )

            usage_info = self._parse_usage_info(
                response_body,
                is_invoke_model=True
            )
            # Parse the JSON response with is_scanned=True for scanned PDFs
            result = self._parse_json_response(
                response_text,
                usage_info,
                duration_ms,
                is_scanned=True
            )
            return result

        except (ClientError, Exception) as e:
            # Get error result with is_scanned=True for scanned PDFs
            error_result = self._handle_api_error(
                e, start_time, api_type="Bedrock invoke_model", is_scanned=True)
            return error_result

    def _extract_json_from_markdown(self, text: str) -> Optional[str]:
        """Extract JSON content from markdown code blocks."""
        patterns = [
            r'```json\s*\n(.*?)\n```',
            r'```\s*\n(.*?)\n```',
        ]

        for pattern in patterns:
            match = re.search(pattern, text, re.DOTALL)
            if match:
                json_content = match.group(1).strip()
                logger.info(
                    "Extracted JSON from markdown code block (pattern: %s)",
                    pattern,
                )
                return json_content

        json_pattern = r'\{.*\}'
        match = re.search(json_pattern, text, re.DOTALL)
        if match:
            json_content = match.group(0).strip()
            logger.info("Extracted JSON-like content from response")
            return json_content

        logger.warning("Could not extract JSON from response text")
        return None


bedrock_service = BedrockService()
