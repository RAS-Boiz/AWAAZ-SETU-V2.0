from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Defaults point at the docker-compose stack from the host, so tests and `uvicorn` run
    # locally without extra setup. Inside containers, .env.local overrides them.
    database_url: str = "postgresql+asyncpg://awaaz:awaaz@localhost:5432/awaaz"
    redis_url: str = "redis://localhost:6379/0"
    voice_wss_base: str = "ws://localhost:8100/ws"
    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:3001"]
    log_level: str = "INFO"


settings = Settings()
