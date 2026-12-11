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
    # Recordings: the voice agent uploads them with CORE_API_SERVICE_TOKEN; links are signed
    # with it too.
    recordings_dir: str = "/data/recordings"
    photos_dir: str = "/data/photos"  # officers' resolution photos (S3 later)
    public_api_base: str = "http://localhost:8000"

    # Server-to-server token the voice agent sends when it files a phone complaint.
    # Empty disables service filing (phone complaints are then rejected).
    core_api_service_token: str = ""
    messaging_provider: str = "fake"  # MESSAGING_PROVIDER; only "fake" exists so far

    # Officer sessions (httpOnly cookie). Set SESSION_COOKIE_SECURE=true behind HTTPS.
    session_cookie_name: str = "awaaz_officer_session"
    session_cookie_secure: bool = False
    session_cookie_domain: str | None = None
    officer_session_hours: int = 12
    officer_max_failed_logins: int = 5
    officer_lockout_minutes: int = 15

    # Citizen phone verification.
    citizen_session_minutes: int = 60
    otp_ttl_minutes: int = 10
    otp_max_attempts: int = 5
    otp_resend_seconds: int = 30
    otp_max_per_hour: int = 5
    # Demo only: return the code in the API response when no real SMS provider exists.
    # Honoured only with MESSAGING_PROVIDER=fake.
    auth_otp_echo: bool = False

    # Citizens: a Fernet key (CITIZEN_DATA_KEY) that encrypts phone numbers and keys their
    # hash. Generate one with `python -m core_api.modules.citizens.keygen`. Empty: complaints
    # are filed without a citizen record (run the backfill once a key is set). Never change
    # it once set: existing rows could no longer be found or decrypted.
    citizen_data_key: str = ""


settings = Settings()
