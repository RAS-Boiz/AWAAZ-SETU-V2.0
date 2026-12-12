"""/understand: transcript -> category, injury, emergency, landmark words, English summary.

Order (sprint plan section 5.2):
1. emergency keywords -> return at once;
2. LLM extraction (Sarvam, strict JSON, short timeout) and the embedding classifier;
3. accept a category only when two independent methods agree, otherwise ask for it;
4. list the fields still missing (location; injury for pothole, drain, garbage).
"""

import asyncio
import logging
import re

import httpx
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.models import (
    Category,
    MissingField,
    UnderstandMethod,
    UnderstandRequest,
    UnderstandResult,
)
from core_api.embeddings import embedder
from core_api.modules.geo.service import resolve
from core_api.modules.understanding import keywords as kw
from core_api.modules.understanding import llm
from core_api.modules.understanding.classifier import Prediction, classifier
from core_api.settings import settings
from core_api.text import normalize, tokens

log = logging.getLogger(__name__)

EMBED_MIN_SCORE = 0.45
EMBED_MIN_MARGIN = 0.05
INJURY_RELEVANT = {Category.POTHOLE, Category.DRAIN, Category.GARBAGE}
LABELS = {
    Category.POTHOLE: "Pothole",
    Category.WATER: "Water supply problem",
    Category.GARBAGE: "Garbage not collected",
    Category.STREETLIGHT: "Streetlight not working",
    Category.DRAIN: "Blocked drain",
    Category.OTHER: "Civic complaint",
}

_CUE_AFTER = re.compile(
    r"((?:\S+ ){0,4}\S+) (?:ke paas|ke pass|ke paas mein|ke saamne|ke samne|ke peeche|"
    r"ke bagal|ke najdeek|ke nazdeek|के पास|के सामने|के पीछे|के बगल|के नज़दीक|के नजदीक)(?: |$)"
)
_CUE_BEFORE = re.compile(
    r"(?:^| )(?:near|opposite|behind|beside|next to|in front of|close to) ((?:\S+ ?){1,5})"
)
_LEADING_JUNK = re.compile(r"^(?:(?:hamare|humare|mere|hamara|yeh|ye|is|us|wo|woh|the|our|my) )+")


def extract_landmark_words(text: str) -> str | None:
    raw = normalize(text)
    if m := _CUE_AFTER.search(raw):
        return _LEADING_JUNK.sub("", m.group(1)).strip() or None
    if m := _CUE_BEFORE.search(raw):
        return m.group(1).strip() or None
    return None


def _keyword_category(hits: dict[Category, int]) -> Category | None:
    if not hits:
        return None
    if len(hits) > 1:
        return None  # two problems in one sentence: ask which one
    return next(iter(hits))


def pick_category(
    llm_cat: Category | None, pred: Prediction | None, kw_cat: Category | None
) -> tuple[Category | None, UnderstandMethod, float]:
    embed_ok = (
        pred is not None and pred.score >= EMBED_MIN_SCORE and pred.margin >= EMBED_MIN_MARGIN
    )
    embed_cat = pred.category if pred is not None and embed_ok else None
    if llm_cat is not None:
        if llm_cat == embed_cat:
            return llm_cat, "llm+embed", 0.9
        if llm_cat == kw_cat:
            return llm_cat, "llm+keywords", 0.85
        if llm_cat is Category.OTHER and kw_cat is None and embed_cat is None:
            # Nothing contradicts "other" (stray dogs, encroachment...): route to the
            # grievance cell rather than asking forever.
            return llm_cat, "llm+keywords", 0.65
        return None, "none", 0.4  # the methods disagree: ask
    if kw_cat is not None:
        if kw_cat == embed_cat:
            return kw_cat, "embed+keywords", 0.8
        # The embeddings veto keywords only when they are clearly sure of another category.
        strongly_other = (
            embed_cat is not None and pred is not None and pred.score >= 0.65 and pred.margin >= 0.1
        )
        if not strongly_other:
            return kw_cat, "keywords", 0.7
    return None, "none", 0.3


async def _llm(text: str) -> llm.LlmExtraction | None:
    try:
        return await asyncio.wait_for(llm.extract(text), timeout=settings.llm_timeout_s)
    except TimeoutError:
        log.warning("understand: LLM timed out after %.1fs", settings.llm_timeout_s)
    except (httpx.HTTPError, ValidationError, KeyError, ValueError, IndexError):
        log.warning("understand: LLM failed; falling back", exc_info=True)
    return None


async def understand(db: AsyncSession, req: UnderstandRequest) -> UnderstandResult:
    text = req.text.strip()
    toks = tokens(text)
    collected = req.collected or {}

    if kw.is_emergency(toks):
        # The emergency fast path skips the LLM. Still resolve the entire utterance so a
        # place spoken in the same sentence is not thrown away (for example, a serious injury
        # report that also names Green Glen Layout, Bellandur).
        matches = await resolve(db, text, settings.city_id)
        landmark = matches[0].name if matches else extract_landmark_words(text)
        result = UnderstandResult(
            category=_keyword_category(kw.category_hits(toks)),
            injury=kw.injury(toks),
            emergency=True,
            landmark_text=landmark,
            summary_en=f"EMERGENCY: {text[:200]}",
            confidence=1.0,
            method="keywords",
            missing_fields=[],
        )
        log.info("understand: emergency by keywords: %r", text[:300])
        return result

    llm_task = asyncio.create_task(_llm(text))
    vector = await embedder.embed(text)
    pred = classifier.predict_vector(vector) if vector is not None else None
    extraction = await llm_task

    kw_cat = _keyword_category(kw.category_hits(toks))
    category, method, confidence = pick_category(
        extraction.category if extraction else None, pred, kw_cat
    )

    injury = kw.injury(toks)  # "chot lagi" -> True, "chot nahi lagi" -> False, unsaid -> None
    if injury is None and extraction is not None and extraction.injury:
        # Trust the LLM only for "someone was hurt": it answers false when injury simply
        # wasn't mentioned, and the agent must then ask (seen on a staging call 2026-12-11).
        injury = True

    landmark = (extraction.landmark_text if extraction else None) or extract_landmark_words(text)
    # Resolve against the complete utterance as well as the model's extracted place. This
    # recovers a specific layout when the model only returns its parent locality, and also
    # handles one-line answers with no explicit "near" cue.
    full_matches = await resolve(db, text, settings.city_id)
    place_matches = await resolve(db, landmark, settings.city_id) if landmark else []
    if full_matches and (
        not place_matches
        or full_matches[0].score > place_matches[0].score
        or (
            full_matches[0].score == place_matches[0].score
            and len(full_matches[0].name) > len(place_matches[0].name)
        )
    ):
        landmark = full_matches[0].name
    elif landmark is None and full_matches:
        landmark = full_matches[0].name
    emergency = bool(extraction and extraction.emergency)

    known = category or collected.get("category")
    missing: list[MissingField] = []
    if known is None:
        missing.append("category")
    if landmark is None and not collected.get("location"):
        missing.append("location")
    if (
        known in INJURY_RELEVANT
        and injury is None
        and collected.get("injury") is None
        and not emergency
    ):
        missing.append("injury")

    summary = extraction.summary_en if extraction and extraction.summary_en else ""
    if not summary:
        label = LABELS[category] if category else "Complaint"
        summary = (
            label
            + (f" near {landmark}" if landmark else "")
            + ("; someone was injured" if injury else "")
        )
    if kw.word_count(toks) < 3:
        confidence = min(confidence, 0.5)  # too short to trust: the agent asks to repeat

    result = UnderstandResult(
        category=category,
        injury=injury,
        emergency=emergency,
        landmark_text=landmark,
        summary_en=summary,
        confidence=confidence,
        method=method,
        missing_fields=missing,
    )
    log.info(
        "understand: text=%r -> %s (embed=%s llm=%s kw=%s model=%s)",
        text[:300],
        result.model_dump_json(),
        f"{pred.category.value}:{pred.score:.2f}/{pred.margin:.2f}" if pred else None,
        extraction.category.value if extraction and extraction.category else None,
        kw_cat.value if kw_cat else None,
        settings.sarvam_chat_model if extraction else "-",
    )
    return result
