import hashlib
import aiofiles
import os
from pathlib import Path
from typing import Tuple
from fastapi import UploadFile, HTTPException, status

from core.config import settings


class FileStorageService:
    def __init__(self):
        self.storage_path = Path(settings.storage_path)
        self.storage_path.mkdir(parents=True, exist_ok=True)

    async def load_file(self, filename: str) -> bytes:
        """
        Load a file from storage by filename and return its content as bytes.

        Args:
            filename: Name of the file in storage

        Returns:
            bytes: File content

        Raises:
            FileNotFoundError: If file doesn't exist
            Exception: For other file reading errors
        """
        file_path = self.storage_path / filename

        if not file_path.exists():
            raise FileNotFoundError(f"File not found: {filename}")

        try:
            async with aiofiles.open(file_path, 'rb') as f:
                return await f.read()
        except Exception as e:
            raise Exception(f"Error reading file {filename}: {str(e)}")

    def _get_file_extension(self, filename: str) -> str:
        """Extract file extension from filename."""
        if not filename:
            return ""
        return Path(filename).suffix.lower()

    def get_file_format(self, filename: str) -> str:
        """Determine file format for Bedrock API."""
        extension = self._get_file_extension(filename).lower()

        format_mapping = {
            '.pdf': 'pdf',
            '.doc': 'doc',
            '.docx': 'docx',
            '.xls': 'xls',
            '.xlsx': 'xlsx',
            '.csv': 'csv',
            '.txt': 'txt',
            '.html': 'html',
            '.md': 'md',
            '.png': 'png',
            '.jpeg': 'jpeg',
            '.jpg': 'jpg',
            '.gif': 'gif'
        }

        return format_mapping.get(extension, 'txt')

    def is_supported_format(self, filename: str) -> bool:
        """Check if file format is supported."""
        extension = self._get_file_extension(filename).lower()
        supported_extensions = {'.pdf', '.docx', '.doc',
                                '.png', '.jpeg', '.jpg', '.gif'}
        return extension in supported_extensions

    def validate_stored_file(self, filename: str) -> int:
        """
        Validate a file that's already stored in the storage path.

        Args:
            filename: Name of the file in storage

        Returns:
            int: File size in bytes

        Raises:
            HTTPException: If file doesn't exist or exceeds size limit
        """
        file_path = os.path.join(settings.storage_path, filename)

        # Check file exists
        if not os.path.exists(file_path):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"File not found: {filename}"
            )

        # Get file size and validate
        file_size = os.path.getsize(file_path)
        self.validate_file_size(file_size)

        return file_size

    def validate_file_size(self, file_size: int) -> None:
        """
        Validate file size against configured maximum.

        Args:
            file_size: File size in bytes

        Raises:
            HTTPException: If file exceeds maximum size
        """
        max_size_bytes = settings.max_file_size_mb * 1024 * 1024

        if file_size > max_size_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"File too large. Maximum size: {settings.max_file_size_mb}MB"
            )

    async def delete_file(self, filenames: list[str]) -> None:
        """
        Delete a file from the storage directory.

        Args:
            filename: List of the files to delete

        Raises:
            FileNotFoundError: If the file does not exist
            Exception: For other file deletion errors
        """
        for filename in filenames:
            file_path = self.storage_path / filename

            if not file_path.exists():
                raise FileNotFoundError(f"File not found: {filename}")

            try:
                os.remove(file_path)
            except Exception as e:
                raise Exception(f"Error deleting file {filename}: {str(e)}")


file_storage = FileStorageService()
