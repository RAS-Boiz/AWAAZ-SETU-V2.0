from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Defaults point at the docker-compose stack from the host, so tests and `uvicorn` run
    # locally without extra setup. Inside containers, .env.local overrides them.
    database_url: str = "postgresql+asyncpg://awaaz:awaaz@localhost:5432/awaaz"
    redis_url: str = "redis://localhost:6379/0"
    voice_wss_base: str = "ws://localhost:8100/ws"
    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:3001"]
    log_level: str = "INFO"
    city_id: str = "bengaluru"
    # Understanding: Sarvam LLM extraction (skipped when no key) + local embeddings.
    sarvam_api_key: str = ""
    sarvam_chat_model: str = "sarvam-105b-conversations"
    llm_timeout_s: float = 0.8
    embeddings_enabled: bool = True
    embedding_cache_dir: str | None = None  # default: fastembed's temp-dir cache
    # Grouping: a new complaint joins an open ticket nearby with a similar meaning.
    group_radius_m: float = 150.0
    group_radius_water_m: float = 300.0
    group_days: int = 30
    group_similarity: float = 0.6
    # Recordings: the voice agent uploads them with this token; links are signed with it.
    internal_api_token: str = ""
    recordings_dir: str = "/data/recordings"
    public_api_base: str = "http://localhost:8000"


settings = Settings()
