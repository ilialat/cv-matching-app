from pydantic_settings import SettingsConfigDict
from pydantic_settings_yaml import YamlBaseSettings


class Settings(YamlBaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        yaml_file="scheduler_config.yml", 
        case_sensitive=False,
        extra="allow"
    )
    # Database connection
    database_url: str

    # Logging settings
    verbose: bool 

    # Storage path
    storage_path: str 

    # Scheduler settings
    scheduler_interval_minutes: int 
    scheduler_max_files_per_run: int 
    scheduler_max_concurrent: int 
    scheduler_max_retries_per_file: int 

    # API settings for internal calls (scheduler -> fastapi)
    api_base_url: str
    api_prefix: str

    # Secret for signing/validating process requests
    secret_key: str


# Global settings instance
settings = Settings()
