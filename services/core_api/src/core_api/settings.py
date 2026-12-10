from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # Defaults point at the docker-compose stack from the host, so tests and `uvicorn` run
    # locally without extra setup. Inside containers, .env.local overrides them.
    database_url: str = "postgresql+asyncpg://awaaz:awaaz@localhost:5432/awaaz"
    redis_url: str = "redis://localhost:6379/0"
    voice_wss_base: str = "ws://localhost:8100/ws"
    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:3001"]
    log_level: str = "INFO"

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


settings = Settings()
