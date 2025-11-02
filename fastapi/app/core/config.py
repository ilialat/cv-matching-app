from pydantic_settings import SettingsConfigDict
from pydantic_settings_yaml import YamlBaseSettings


class Settings(YamlBaseSettings):

    model_config = SettingsConfigDict(
        env_file=".env",
        yaml_file="app_config.yml",
        case_sensitive=False,
        extra="allow"
    )

    aws_access_key: str
    aws_secret_access_key: str
    aws_region: str

    database_url: str

    verbose: bool
    max_file_size_mb: float
    matching_retries: int  # Number of retries for CV-Job matching operations

    bedrock_model_id: str
    bedrock_max_tokens: int
    bedrock_temperature: float
    bedrock_top_p: float
    bedrock_seed: int
    bedrock_read_timeout: int
    bedrock_connect_timeout: int
    bedrock_internal_retries: int

    # Must match whatever is in docker-compose.yml
    storage_path: str

    # API settings for internal calls (scheduler -> fastapi)
    api_base_url: str
    api_prefix: str
    # Secret for signing/validating process requests
    secret_key: str

    # Prompt version settings
    prompt_extraction_version: str
    prompt_matching_version: str

    # Sentry configuration
    sentry_dsn: str = ""
    environment: str = "development"

    # File management configuration
    delete_processed_files: bool = True


settings = Settings()
