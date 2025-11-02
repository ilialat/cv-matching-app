from typing import Union, List
import time


def generate_operation_id(checksum: str, attempt: int) -> str:
    """Generate unique operation ID for tracking."""
    timestamp = int(time.time() * 1000)
    return f"op_{checksum[:8]}_{timestamp}_attempt_{attempt}"


def format_file_size(size_bytes: int) -> str:
    """Format file size in human readable format."""
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.1f} KB"
    elif size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    else:
        return f"{size_bytes / (1024 * 1024 * 1024):.1f} GB"


def sanitize_filename(filename: str) -> str:
    """Sanitize filename for safe storage."""
    import re
    sanitized = re.sub(r'[<>:"/\\|?*]', '_', filename)
    if len(sanitized) > 255:
        name, ext = sanitized.rsplit(
            '.', 1) if '.' in sanitized else (sanitized, '')
        max_name_length = 255 - len(ext) - 1 if ext else 255
        sanitized = name[:max_name_length] + ('.' + ext if ext else '')
    return sanitized


def merge_operation_ids(existing_ids: List[str], new_ids: List[str]) -> List[str]:
    """Merge operation ID lists, avoiding duplicates."""
    merged = list(existing_ids)
    for new_id in new_ids:
        if new_id not in merged:
            merged.append(new_id)
    return merged


def sanitize_filename_for_bedrock(filename: str) -> str:
    """
    Sanitize filename for Bedrock API requirements:
    - Only alphanumeric characters, whitespace, hyphens, parentheses, and square brackets
    - No more than one consecutive whitespace character
    """
    import re

    sanitized = re.sub(r'[^a-zA-Z0-9\s\-\(\)\[\]]', '_', filename)

    sanitized = re.sub(r'\s+', ' ', sanitized)

    sanitized = sanitized.strip()

    if not sanitized or len(sanitized) < 3:
        sanitized = "document.pdf"

    return sanitized


def fix_interval_quotes(content: str, start_str: str, end_str: str):
    """
    Fix interval quotes in a given string content.

    Given a string content and start/end strings, this function will find the
    first occurrence of the start string and the last occurrence of the end
    string, and replace all double quotes inside this interval with single
    quotes. If the start/end strings are not found or if the start string is
    after the end string, the original content is returned.

    Parameters
    ----------
    content : str
        The string to be processed
    start_str : str
        The string that marks the start of the interval
    end_str : str
        The string that marks the end of the interval

    Returns
    -------
    str
        The processed string
    """
    start = content.find(start_str) + len(start_str)
    while start < len(content) and content[start] != '"':
        start += 1
    end = content.find(end_str) - 1
    while end > 0 and content[end] != '"':
        end -= 1
    if (start >= len(content)) or (end <= 0) or (start >= end):
        # worse situation than expected
        return content

    return content[:start+1] + content[start+1:end-1].replace('"', "'").replace('\\', '') + content[end:]


def fix_json_errors(json_str: str) -> str:
    """
    Fixes JSON errors within a string by replacing invalid quotes and 
    ensuring proper escaping of special characters.

    This function first corrects quote inconsistencies within specified
    intervals using the `fix_interval_quotes` function. Then, it iterates
    through the JSON string to ensure quotes are properly closed and special
    characters like newlines, tabs, and carriage returns are escaped when 
    within open quotes.

    Parameters
    ----------
    json_str : str
        The JSON string to be processed.

    Returns
    -------
    str
        The fixed JSON string with errors corrected.
    """
    json_str = fix_interval_quotes(json_str, '"about_me":', '"full_text":')
    json_str = fix_interval_quotes(json_str, '"full_text":', '"location":')
    fixed_str = ""
    double_quote_open = False
    for i in range(len(json_str)):
        error = False
        if json_str[i] == '"':
            if double_quote_open == False:
                double_quote_open = True
            else:
                # we need to check that next characters meet json rules
                if (i+1 < len(json_str) and json_str[i+1] not in ' ,:]}\n') or \
                    (i+2 < len(json_str) and json_str[i+2] not in ' ,[]{}"\n') or \
                        (i+3 < len(json_str) and json_str[i+2] != '"' and json_str[i+3] not in 'n ,[]{}"\n'):
                    if json_str[i-1] != '\\':
                        fixed_str += '\\'
                else:
                    double_quote_open = False
            fixed_str += json_str[i]
        elif double_quote_open:
            if json_str[i] == '\n':
                fixed_str += '\\n'
            elif json_str[i] == '\t':
                fixed_str += '\\t'
            elif json_str[i] == '\r':
                fixed_str += '\\r'
            else:
                fixed_str += json_str[i]
        else:
            fixed_str += json_str[i]
    return fixed_str


def is_scanned_pdf(file_bytes: Union[bytes, bytearray, memoryview],
                   min_text_chars: int = 10) -> bool:
    """
    Return True if the PDF (given as bytes) looks like a scanned document
    (images only, no real text layer).

    Heuristic:
      - Every page has < min_text_chars extractable characters, AND
      - At least half of the pages contain at least one raster image.
    """
    import fitz  # PyMuPDF

    # Open from memory
    with fitz.open(stream=file_bytes, filetype="pdf") as doc:
        if doc.is_encrypted and not doc.authenticate(""):
            raise ValueError(
                "PDF is encrypted and requires a password to inspect.")

        total_pages = len(doc)
        if total_pages == 0:
            return False  # empty doc isn't "scanned"

        texty_pages = 0
        image_pages = 0

        for page in doc:
            text = page.get_text("text").strip()
            if len(text) >= min_text_chars:
                texty_pages += 1

            # Count raster image XObjects on the page
            if len(page.get_images(full=True)) > 0:
                image_pages += 1

        # "Scanned" if there is effectively no text layer and images dominate
        return texty_pages == 0 and image_pages >= max(1, total_pages // 2)
