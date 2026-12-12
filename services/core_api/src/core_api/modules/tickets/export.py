"""The ticket list as an Excel workbook, for analysis outside the dashboard.

Two sheets: Tickets (one row per ticket, as the dashboard lists them) and Reports (one row per
citizen report, with what they said). Times are India time. Callers' numbers are masked, as on
the ticket page. Every text cell is stored as text, never as a formula, so a transcript that
starts with "=" cannot run anything when the file is opened (CSV/formula injection).
"""

from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta, timezone
from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

IST = timezone(timedelta(hours=5, minutes=30))
OPEN = {"new", "acknowledged", "in_progress", "reopened"}
LANGUAGES = {"hi": "Hindi", "en": "English", "kn": "Kannada", "ta": "Tamil", "te": "Telugu",
             "bn": "Bengali", "mr": "Marathi", "ml": "Malayalam"}  # fmt: skip
CATEGORIES = {
    "pothole": "Potholes & damaged roads",
    "water": "Water supply",
    "garbage": "Garbage collection",
    "streetlight": "Streetlights",
    "drain": "Drains & sewage",
    "other": "Other civic issues",
}

# (header, column width)
TICKET_COLUMNS = [
    ("Ticket no.", 11), ("Filed (IST)", 17), ("Category", 24), ("Status", 13),
    ("Priority", 10), ("Department", 26), ("Deadline (IST)", 17), ("Overdue", 9),
    ("Resolved (IST)", 17), ("Days to resolve", 9), ("Reports", 9), ("Injury", 8),
    ("Emergency", 10), ("Needs a place", 10), ("Place said", 30), ("Landmark", 24),
    ("Corporation", 12), ("Ward no.", 9), ("Ward name", 24), ("Latitude", 11),
    ("Longitude", 11), ("Location source", 14), ("Summary (English)", 60),
]  # fmt: skip
REPORT_COLUMNS = [
    ("Ticket no.", 11), ("Reported (IST)", 17), ("Language", 10), ("Caller", 12),
    ("Injury", 8), ("Emergency", 10), ("Place said", 30), ("What the citizen said", 70),
    ("Summary (English)", 60),
]  # fmt: skip


def local(value: datetime | None) -> datetime | None:
    """India time without a zone: Excel has no time zones."""
    return value.astimezone(IST).replace(tzinfo=None) if value else None


def yes_no(value: bool | None) -> str:
    return "Yes" if value else "No"


def _sheet(ws: Worksheet, columns: Sequence[tuple[str, int]], rows: Iterable[list[Any]]) -> None:
    ws.append([name for name, _ in columns])
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F3A5F")
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    for row in rows:
        ws.append(row)
        for cell in ws[ws.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"  # text, never a formula
            elif isinstance(cell.value, datetime):
                cell.number_format = "yyyy-mm-dd hh:mm"
    for i, (_, width) in enumerate(columns, start=1):
        ws.column_dimensions[get_column_letter(i)].width = width
    ws.freeze_panes = "B2"
    ws.auto_filter.ref = ws.dimensions


def workbook(
    tickets: Sequence[dict[str, Any]],
    reports: Sequence[dict[str, Any]],
    now: datetime,
) -> bytes:
    """`tickets`: the dashboard summaries plus `resolved_at`; `reports`: one per complaint."""
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Tickets"
    rows = []
    for t in tickets:
        created = datetime.fromisoformat(t["created_at"])
        deadline = datetime.fromisoformat(t["deadline_at"]) if t["deadline_at"] else None
        resolved: datetime | None = t["resolved_at"]
        ward = t["ward"]
        rows.append([
            t["number"],
            local(created),
            CATEGORIES.get(str(t["category"]), str(t["category"])),
            str(t["status"]).replace("_", " ").capitalize(),
            str(t["priority"]).capitalize(),
            t["department"],
            local(deadline),
            yes_no(t["status"] in OPEN and deadline is not None and deadline < now),
            local(resolved),
            round((resolved - created).total_seconds() / 86400, 1) if resolved else None,
            t["reporter_count"],
            yes_no(t["injury"]),
            yes_no(t["emergency"]),
            yes_no(t["needs_review"]),
            t["place_text"],
            t["landmark_name"],
            ward.corporation if ward else None,
            ward.number if ward else None,
            ward.name if ward else None,
            round(t["lat"], 6) if t["lat"] is not None else None,
            round(t["lng"], 6) if t["lng"] is not None else None,
            str(t["location_source"]).replace("_", " "),
            t["summary_en"],
        ])  # fmt: skip
    _sheet(ws, TICKET_COLUMNS, rows)

    ws = wb.create_sheet("Reports")
    _sheet(
        ws,
        REPORT_COLUMNS,
        (
            [
                r["ticket_number"],
                local(r["created_at"]),
                LANGUAGES.get(r["lang"].split("-")[0].lower(), r["lang"]),
                r["caller"],
                yes_no(r["injury"]),
                yes_no(r["emergency"]),
                r["place_text"],
                r["transcript"],
                r["summary_en"],
            ]
            for r in reports
        ),
    )
    for row in ws.iter_rows(min_row=2, min_col=8, max_col=9):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")

    out = BytesIO()
    wb.save(out)
    return out.getvalue()
