from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    temporal_address: str = "localhost:7233"
    temporal_namespace: str = "default"
    redis_url: str = "redis://localhost:6379/0"
    tickets_task_queue: str = "tickets"
    consumer_name: str = "worker-1"
    log_level: str = "INFO"


settings = Settings()
