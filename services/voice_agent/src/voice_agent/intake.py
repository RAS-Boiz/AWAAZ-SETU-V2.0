"""Small deterministic intake state machine; model output never files a ticket by itself."""

from dataclasses import dataclass, field
from enum import StrEnum

from awaaz_contracts.models import Category


class IntakeState(StrEnum):
    LISTENING = "listening"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"


@dataclass
class Intake:
    state: IntakeState = IntakeState.LISTENING
    transcript: str = ""
    category: Category = Category.OTHER
    attempts: int = 0
    history: list[str] = field(default_factory=list)

    def add_transcript(self, text: str) -> None:
        clean = " ".join(text.split())
        if not clean or self.state in {IntakeState.CONFIRMED, IntakeState.CANCELLED}:
            return
        self.transcript = " ".join(part for part in (self.transcript, clean) if part)
        self.history.append(clean)
        self.category = detect_category(self.transcript)
        self.attempts += 1
        self.state = IntakeState.AWAITING_CONFIRMATION

    def confirm(self, accepted: bool) -> bool:
        """Return True only when a non-empty complaint is explicitly confirmed."""
        if self.state != IntakeState.AWAITING_CONFIRMATION:
            return False
        self.state = IntakeState.CONFIRMED if accepted else IntakeState.CANCELLED
        return accepted


def detect_category(text: str) -> Category:
    value = text.casefold()
    phrases = {
        Category.POTHOLE: ("pothole", "road", "गड्ढा", "सड़क", "குழி", "சாலை"),
        Category.WATER: ("water", "tap", "पानी", "नल", "தண்ணீர்", "குடிநீர்"),
        Category.GARBAGE: ("garbage", "trash", "कचरा", "குப்பை"),
        Category.STREETLIGHT: ("streetlight", "street light", "light", "बत्ती", "விளக்கு"),
        Category.DRAIN: ("drain", "sewage", "नाली", "கழிவுநீர்"),
    }
    for category, terms in phrases.items():
        if any(term in value for term in terms):
            return category
    return Category.OTHER
