"""Environment-only connection settings. Secret values never appear in repr."""

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: SecretStr
    source_schema: str = Field(default="public", pattern=r"^[a-zA-Z_][a-zA-Z0-9_]*$")
    euri_api_key: SecretStr
    euri_base_url: str = "https://api.euron.one/api/v1/euri"
    llm_model: str = "gemini-2.5-flash"
    embedding_model: str = Field(
        default="gemini-embedding-2", pattern=r"^gemini-embedding-2(-preview)?$"
    )
    embedding_dimensions: int = Field(default=3072, ge=128, le=3072)
    qdrant_url: str
    qdrant_api_key: SecretStr
    qdrant_collection: str = "sentinel_gemini_embedding_2"
    qdrant_dataset_id: str = "14fd93076070d158aabac46e"
    neo4j_uri: str
    neo4j_username: str
    neo4j_password: SecretStr
    neo4j_database: str = "neo4j"
    neo4j_project: str = "sentinel_fraud_graph"
    api_token: SecretStr = SecretStr("")
