from functools import lru_cache
from typing import Literal

from pydantic import Field, HttpUrl
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Read from the environment, prefix APP_.

    There's deliberately no setting that turns a security control off (ARCHITECTURE decision 10).
    """

    model_config = SettingsConfigDict(env_prefix="APP_", extra="forbid", frozen=True)

    environment: Literal["local", "test", "production"] = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    table_name: str = Field(default="notes", min_length=3, max_length=255, pattern=r"^[A-Za-z0-9_.-]+$")
    # Only for DynamoDB Local. Unset, boto3 uses the real service for the region it runs in.
    dynamodb_endpoint_url: HttpUrl | None = None

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
