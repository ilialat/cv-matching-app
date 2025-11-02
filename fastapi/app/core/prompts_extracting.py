from core.config import settings


SYSTEM_PROMPTS = {
    "v1.0": """YOUR PROMPT HERE""",

    "v1.1": """YOUR PROMPT HERE"""

}


def get_current_prompt() -> str:
    """Get the current active system prompt."""
    return SYSTEM_PROMPTS[settings.prompt_extraction_version]


def get_prompt_version() -> str:
    """Get the current prompt version."""
    return settings.prompt_extraction_version
