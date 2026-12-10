from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    core_api_url: str = "http://localhost:8000"
    core_api_timeout_s: float = 3.0
    core_api_service_token: str = ""  # CORE_API_SERVICE_TOKEN: lets the agent file complaints
    understand_timeout_s: float = 3.0  # /understand gives the LLM 0.8 s, then falls back itself
    speech_ai_url: str = "http://localhost:8200"
    speech_language: str = "hi-IN"
    speech_team_token: str = ""  # sent as a Bearer token when speech_ai requires one
    stt_timeout_s: float = 10.0
    tts_timeout_s: float = 5.0

    # Turn-taking, in milliseconds of call audio.
    utterance_silence_ms: int = 900  # quiet that ends an utterance
    speech_start_ms: int = 200  # loud audio that starts one (and interrupts the agent)
    max_utterance_ms: int = 15_000
    no_input_ms: int = 7_000  # silence after a question before asking again
    max_call_ms: int = 600_000  # a call longer than 10 minutes is wound up
    recording_max_bytes: int = 28 * 1024 * 1024  # under the Core API's 30 MB limit

    log_level: str = "INFO"


settings = Settings()
