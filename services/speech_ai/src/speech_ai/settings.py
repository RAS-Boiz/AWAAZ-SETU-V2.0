from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    model_name: str = "base"
    model_device: str = "cpu"
    compute_type: str = "int8"
    model_cache: str = "/models"
    max_audio_bytes: int = 20_000_000


settings = Settings()
