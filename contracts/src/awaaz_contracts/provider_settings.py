"""Environment-selected provider names with safe local defaults."""

from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict


class ProviderSettings(BaseModel):
    model_config = ConfigDict(frozen=True)

    speech_to_text: str = "fake"
    text_to_speech: str = "fake"
    llm: str = "disabled"
    telephony: str = "fake"
    messaging: str = "fake"
    government_portal: str = "draft_only"

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "ProviderSettings":
        """Read provider selectors without requiring secrets or a .env file."""
        return cls(
            speech_to_text=env.get("STT_PROVIDER", "fake"),
            text_to_speech=env.get("TTS_PROVIDER", "fake"),
            llm=env.get("LLM_PROVIDER", "disabled"),
            telephony=env.get("TELEPHONY_PROVIDER", "fake"),
            messaging=env.get("MESSAGING_PROVIDER", "fake"),
            government_portal=env.get("GOVERNMENT_PORTAL_PROVIDER", "draft_only"),
        )
