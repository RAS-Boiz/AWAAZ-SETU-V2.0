"""Validate and install all Bengaluru wards or an explicit pilot subset."""

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from core_api.db.session import SessionLocal
from core_api.modules.wards import assign_landmark_wards

CORPORATION_COUNTS = {"Central": 63, "East": 50, "North": 72, "South": 72, "West": 112}


def parse_wards(
    document: dict[str, Any], *, pilot_wards: set[tuple[str, int]] | None = None
) -> list[dict[str, Any]]:
    if document.get("type") != "FeatureCollection":
        raise ValueError("Expected a GeoJSON FeatureCollection")
    expected = {
        (corporation, number)
        for corporation, count in CORPORATION_COUNTS.items()
        for number in range(1, count + 1)
    }
    if pilot_wards is not None:
        if not pilot_wards or not pilot_wards <= expected:
            raise ValueError("Pilot selection must contain valid corporation and ward pairs")
        expected = pilot_wards
    wards = []
    seen = set()
    for feature in document["features"]:
        props = feature["properties"]
        corporation = props["Corporation"].strip()
        number = int(props["ward_id"])
        key = (corporation, number)
        if pilot_wards is not None and key not in pilot_wards:
            continue
        name = props["ward_name"].strip()
        name_kn = props["ward_name_kn"].strip()
        geometry = feature["geometry"]
        if key not in expected or key in seen or not name or not name_kn:
            raise ValueError(f"Invalid or duplicate ward: {corporation} {number}")
        if geometry["type"] == "GeometryCollection" and all(
            part["type"] in {"Polygon", "MultiPolygon"} for part in geometry["geometries"]
        ):
            geometry = {
                "type": "MultiPolygon",
                "coordinates": [
                    polygon
                    for part in geometry["geometries"]
                    for polygon in (
                        [part["coordinates"]] if part["type"] == "Polygon" else part["coordinates"]
                    )
                ],
            }
        if geometry["type"] not in {"Polygon", "MultiPolygon"}:
            raise ValueError(f"Non-polygon ward: {corporation} {number}")
        wards.append(
            {
                "corporation": corporation,
                "number": number,
                "name": name,
                "name_kn": name_kn,
                "geometry": json.dumps(geometry),
            }
        )
        seen.add(key)
    if seen != expected:
        raise ValueError(f"Incomplete ward dataset: missing {len(expected - seen)} wards")
    return wards


async def install_wards(
    wards: list[dict[str, Any]],
    version: str,
    source_url: str,
    *,
    pilot: bool = False,
    session_factory: async_sessionmaker[AsyncSession] = SessionLocal,
) -> None:
    async with session_factory.begin() as db:
        await db.execute(
            text("""
                CREATE TEMP TABLE ward_import ON COMMIT DROP AS
                SELECT corporation, number, name, name_kn, NOT ST_IsValid(raw) AS repaired,
                       -- Published boundaries often have tiny self-intersections: repair them
                       -- and keep the polygons. A shape that collapses stays empty and fails.
                       ST_Multi(ST_CollectionExtract(ST_MakeValid(raw), 3)) AS boundary
                FROM jsonb_to_recordset(CAST(:wards AS jsonb))
                    AS ward(corporation text, number integer, name text,
                            name_kn text, geometry text),
                     ST_Force2D(ST_GeomFromGeoJSON(geometry)) AS raw
            """),
            {"wards": json.dumps(wards)},
        )
        repaired = [
            f"{corporation} {number}"
            for corporation, number in await db.execute(
                text(
                    "SELECT corporation, number FROM ward_import WHERE repaired "
                    "ORDER BY corporation, number"
                )
            )
        ]
        invalid = await db.execute(
            text("""
            SELECT corporation, number,
                   CASE WHEN ST_IsValid(boundary) THEN 'empty or outside Bengaluru'
                        ELSE ST_IsValidReason(boundary) END AS reason
            FROM ward_import
            WHERE NOT ST_IsValid(boundary) OR ST_IsEmpty(boundary)
               OR NOT ST_CoveredBy(boundary, ST_MakeEnvelope(77.3, 12.6, 78, 13.4, 4326))
            ORDER BY corporation, number
        """)
        )
        problems = [f"{corporation} {number}: {reason}" for corporation, number, reason in invalid]
        if problems:
            raise ValueError("Invalid ward boundaries: " + "; ".join(problems))

        await db.execute(text("LOCK TABLE bengaluru_wards IN SHARE ROW EXCLUSIVE MODE"))
        if pilot:
            conflict = await db.scalar(
                text("SELECT EXISTS (SELECT 1 FROM bengaluru_wards WHERE boundary_version <> :v)"),
                {"v": version},
            )
            if conflict:
                raise ValueError(
                    "Pilot wards must use the same boundary version as installed wards"
                )
        else:
            await db.execute(text("DELETE FROM bengaluru_wards"))
        await db.execute(
            text("""
                INSERT INTO bengaluru_wards
                    (corporation, number, name, name_kn, boundary_version, source_url, boundary)
                SELECT corporation, number, name, name_kn, :boundary_version, :source_url, boundary
                FROM ward_import
                ON CONFLICT (corporation, number) DO UPDATE
                SET name = EXCLUDED.name, name_kn = EXCLUDED.name_kn,
                    boundary_version = EXCLUDED.boundary_version,
                    source_url = EXCLUDED.source_url, boundary = EXCLUDED.boundary
            """),
            {"boundary_version": version, "source_url": source_url},
        )
        assigned = await assign_landmark_wards(db)
    print(f"Installed {len(wards)} Bengaluru wards ({version})")
    if repaired:
        print(f"Repaired self-intersecting boundaries: {', '.join(repaired)}")
    print(f"Gave {assigned} landmark tickets their ward")


def parse_pilot_ward(value: str) -> tuple[str, int]:
    corporation, separator, number = value.partition(":")
    if not separator or not number.isascii() or not number.isdecimal():
        raise argparse.ArgumentTypeError("Use Corporation:ward-number, for example East:47")
    return corporation.strip().title(), int(number)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("geojson", type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--source-url", required=True)
    parser.add_argument(
        "--pilot-ward",
        action="append",
        type=parse_pilot_ward,
        help="Import only this corporation and ward pair. Repeat to include additional wards.",
    )
    args = parser.parse_args()
    try:
        selection = set(args.pilot_ward) if args.pilot_ward else None
        wards = parse_wards(
            json.loads(args.geojson.read_text(encoding="utf-8-sig")),
            pilot_wards=selection,
        )
        asyncio.run(
            install_wards(wards, args.version, args.source_url, pilot=selection is not None)
        )
    except (KeyError, TypeError, ValueError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    main()
