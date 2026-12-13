from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    core_api_url: str = "http://localhost:8000"
    core_api_timeout_s: float = 3.0
    place_search_extra_s: float = 2.0  # /geo/resolve with a map search (Ola Maps) may be slower
    core_api_service_token: str = ""  # CORE_API_SERVICE_TOKEN: lets the agent file complaints
    understand_timeout_s: float = 3.0  # /understand gives the LLM 0.8 s, then falls back itself
    speech_ai_url: str = "http://localhost:8200"
    # Intake calls start with "Kannada 1, Hindi 2, English 3, Tamil 4, Telugu 5". Off: Hindi.
    language_menu: bool = True
    speech_team_token: str = ""  # sent as a Bearer token when speech_ai requires one
    stt_timeout_s: float = 10.0
    tts_timeout_s: float = 5.0
    # AI_REPLIES: the questions, "didn't catch that" and the read-back are worded by the AI
    # from what the caller just said (speech_ai /phone/reply), and an answer to "where is it?"
    # that isn't a place is asked again. Slow or failed: the fixed line is said instead.
    ai_replies: bool = True
    ai_timeout_s: float = 2.5

    # Turn-taking, in milliseconds of call audio.
    utterance_silence_ms: int = 1_100  # tolerate natural pauses in phone speech
    speech_start_ms: int = 200  # speech that starts one
    barge_in_ms: int = 400  # speech that interrupts the agent while it talks (not a horn)
    min_voiced_ms: int = 250  # less speech than this in an utterance: a blip, not sent to STT
    unclear_min_voiced_ms: int = 700  # this much speech, unreadable: "the line is not clear"
    hold_extra_ms: int = 15_000  # "wait, one minute": this much longer before asking again
    max_utterance_ms: int = 25_000  # leave headroom under Saaras REST's 30-second limit
    no_input_ms: int = 7_000  # silence after a question before asking again
    max_call_ms: int = 600_000  # a call longer than 10 minutes is wound up
    recording_max_bytes: int = 28 * 1024 * 1024  # under the Core API's 30 MB limit

    # "Ek second": said when /understand or /geo/resolve hasn't answered after this long.
    filler_after_ms: int = 1000

    # Redis `session:{id}`: the call so far, saved after every turn. Empty = don't save.
    redis_url: str = ""
    session_ttl_s: int = 3600

    log_level: str = "INFO"


settings = Settings()
