"""SMS delivery behind the Layer 4 `Messaging` port. Only the local fake exists so far."""

import logging
import uuid

from awaaz_contracts.providers import Messaging
from core_api.modules.auth.security import mask_phone
from core_api.settings import settings

log = logging.getLogger(__name__)


class FakeMessaging:
    """Sends nothing. Logs the message with the number masked, so local runs can read codes."""

    async def send(self, phone_number: str, message: str, *, language: str) -> str:
        log.warning("FAKE SMS to %s (%s): %s", mask_phone(phone_number), language, message)
        return f"fake-{uuid.uuid4()}"


def get_messaging() -> Messaging:
    if settings.messaging_provider == "fake":
        return FakeMessaging()
    raise RuntimeError(f"MESSAGING_PROVIDER={settings.messaging_provider!r} has no adapter yet")


def otp_echo_enabled() -> bool:
    return settings.auth_otp_echo and settings.messaging_provider == "fake"
