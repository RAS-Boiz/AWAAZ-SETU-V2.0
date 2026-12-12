"""LLM extraction with Sarvam: temperature 0, strict JSON schema, validated with Pydantic.

Only the complaint text is sent, never the caller's phone number.
"""

import logging

import httpx
from pydantic import BaseModel

from awaaz_contracts.models import Category
from core_api.settings import settings

log = logging.getLogger(__name__)

SARVAM_CHAT = "https://api.sarvam.ai/v1/chat/completions"

SYSTEM = (
    "You extract fields from a citizen's civic complaint in Bengaluru, spoken in Hindi, "
    "Hinglish, Kannada or English. Categories: pothole (damaged road), water (drinking water "
    "supply or pipe leak), garbage (waste not collected), streetlight (street lamp not "
    "working), drain (blocked drain, sewage, waterlogging), other. Use null when the text "
    "does not say. landmark_text must preserve the complete place name exactly as spoken, "
    "including a specific layout or street and its broader locality/city when both are present "
    "(for example, 'Green Glen Layout, Bellandur'); do not replace a specific layout with only "
    "the broader locality. Exclude the problem and injury details from landmark_text. For a "
    "phrase like 'near MG Road bus stop', keep 'MG Road bus stop'. Use null only when no place "
    "is present. injury is true only if someone was hurt, false if the caller says nobody was "
    "hurt. emergency is true for fire, electrocution, a fallen live wire, severe bleeding, "
    "unconsciousness, breathing difficulty, a gas leak or a collapse. summary_en is one short "
    "English sentence. Return only JSON."
)

SCHEMA = {
    "type": "object",
    "properties": {
        "category": {"type": ["string", "null"], "enum": [*(c.value for c in Category), None]},
        "injury": {"type": ["boolean", "null"]},
        "emergency": {"type": "boolean"},
        "landmark_text": {"type": ["string", "null"]},
        "summary_en": {"type": "string"},
    },
    "required": ["category", "injury", "emergency", "landmark_text", "summary_en"],
    "additionalProperties": False,
}


class LlmExtraction(BaseModel):
    category: Category | None
    injury: bool | None
    emergency: bool
    landmark_text: str | None
    summary_en: str


# Tests swap this for an httpx.MockTransport.
transport: httpx.AsyncBaseTransport | None = None


async def extract(text: str) -> LlmExtraction | None:
    """None when there is no key; raises on HTTP errors and invalid output (caller falls back)."""
    if not settings.sarvam_api_key:
        return None
    async with httpx.AsyncClient(timeout=settings.llm_timeout_s + 1, transport=transport) as c:
        response = await c.post(
            SARVAM_CHAT,
            headers={"api-subscription-key": settings.sarvam_api_key},
            json={
                "model": settings.sarvam_chat_model,
                "temperature": 0,
                "max_tokens": 200,
                "messages": [
                    {"role": "system", "content": SYSTEM},
                    {"role": "user", "content": text},
                ],
                "response_format": {
                    "type": "json_schema",
                    "json_schema": {"name": "complaint_fields", "strict": True, "schema": SCHEMA},
                },
            },
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        return LlmExtraction.model_validate_json(content)
