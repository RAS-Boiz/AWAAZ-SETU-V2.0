from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    core_api_url: str = "http://localhost:8000"
    core_api_timeout_s: float = 3.0
    speech_ai_url: str = "http://localhost:8200"
    speech_language: str = "hi"
    utterance_silence_ms: int = 900
    log_level: str = "INFO"


settings = Settings()
