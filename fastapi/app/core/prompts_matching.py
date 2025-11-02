
from core.config import settings


MATCHING_PROMPTS = {
    "v1.0": """YOUR PROMPT HERE"""
}


def get_current_matching_prompt() -> str:
    """Get the current active matching prompt."""
    return MATCHING_PROMPTS[settings.prompt_matching_version]


def get_matching_prompt_version() -> str:
    """Get the current matching prompt version."""
    return settings.prompt_matching_version
