"""Suggest ward names from reported place text without verifying jurisdiction."""

import re
from collections import defaultdict
from pathlib import Path

from pydantic import TypeAdapter

from awaaz_contracts.bengaluru import AREAS, BY_ALIAS, normalize
from awaaz_contracts.models import WardIdentity

WARD_CATALOG = TypeAdapter(list[WardIdentity]).validate_json(
    Path(__file__).with_name("bengaluru_ward_names.json").read_bytes()
)


def build_index() -> dict[str, list[WardIdentity]]:
    index: dict[str, list[WardIdentity]] = defaultdict(list)
    for ward in WARD_CATALOG:
        names = {normalize(ward.name), normalize(ward.name_kn)}
        names |= {name.removesuffix(" ward").removesuffix(" ವಾರ್ಡ್").strip() for name in names}
        areas = {BY_ALIAS[name] for name in names if name in BY_ALIAS}
        for area in AREAS:
            if area in areas:
                names.update(normalize(alias) for alias in (area.name, *area.aliases))
        for name in names:
            if name:
                index[name].append(ward)
    return dict(index)


WARD_BY_NAME = build_index()
WARD_NAME_PATTERN = re.compile(
    r"(?<!\S)(?:"
    + "|".join(re.escape(name) for name in sorted(WARD_BY_NAME, key=len, reverse=True))
    + r")(?!\S)"
)


def suggest_wards(place_text: str | None) -> list[WardIdentity]:
    if not place_text:
        return []
    matches = WARD_NAME_PATTERN.findall(normalize(place_text))
    wards = {
        (ward.corporation, ward.number): ward for match in matches for ward in WARD_BY_NAME[match]
    }
    return [wards[key] for key in sorted(wards)]
