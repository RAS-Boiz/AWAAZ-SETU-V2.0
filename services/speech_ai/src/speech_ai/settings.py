from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    model_name: str = "base"
    model_device: str = "cpu"
    compute_type: str = "int8"
    model_cache: str = "/models"
    max_audio_bytes: int = 20_000_000
    sarvam_api_key: str = ""
    speech_team_token: str = ""
    speech_require_team_token: bool = False
    sarvam_chat_model: str = "sarvam-105b-conversations"
    sarvam_tts_model: str = "bulbul:v4-flash"
    cors_origins: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]


settings = Settings()
