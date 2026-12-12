from typing import Literal

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    temporal_address: str = "localhost:7233"
    temporal_namespace: str = "default"
    redis_url: str = "redis://localhost:6379/0"
    database_url: str = "postgresql+asyncpg://awaaz:awaaz@localhost:5432/awaaz"
    geocoder_provider: Literal["bengaluru", "nominatim", "disabled"] = "bengaluru"
    geocoder_user_agent: str = ""  # required only for Nominatim; include an operator contact
    geocoder_nominatim_url: str = "https://nominatim.openstreetmap.org/search"
    tickets_task_queue: str = "tickets"
    consumer_name: str = "worker-1"
    log_level: str = "INFO"


settings = Settings()
