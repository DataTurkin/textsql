from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', env_file_encoding='utf-8')

    APP_PORT: int = 8080

    LLM_BASE_URL: str
    LLM_API_KEY: str
    LLM_MODEL: str
    LLM_TIMEOUT_SEC: float = 120.0

    QDRANT_URL: str
    MEILI_URL: str
    MEILI_MASTER_KEY: str

    EXECUTION_DIALECT: str = "postgres"
    PG_DSN: str | None = None

settings = Settings()
