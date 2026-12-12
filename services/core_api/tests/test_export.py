"""GET /tickets/export: the officer's tickets as an Excel workbook."""

from io import BytesIO
from typing import Any

from openpyxl import load_workbook
from sqlalchemy import text

PASSWORD = "correct horse battery"


async def _file(client: Any, key: str, **body: Any) -> dict[str, Any]:
    r = await client.post(
        "/complaints",
        json={"session_id": key, "caller_phone": "+919876543210", "category": "pothole"} | body,
        headers={"Idempotency-Key": key},
    )
    assert r.status_code == 200, r.text
    return dict(r.json())


def _book(content: bytes) -> Any:
    return load_workbook(BytesIO(content))


def _rows(ws: Any) -> list[dict[str, Any]]:
    header = [c.value for c in ws[1]]
    rows = ws.iter_rows(min_row=2, values_only=True)
    return [dict(zip(header, row, strict=True)) for row in rows]


async def test_anonymous_cannot_export(client):
    assert (await client.get("/tickets/export")).status_code == 401


async def test_export_has_tickets_and_reports(staff):
    filed = await _file(
        staff,
        "e1",
        transcript="सड़क पर बड़ा गड्ढा है",
        summary_en="Large pothole on the road",
        lang="hi-IN",
        place_text="near Silk Board",
        injury=True,
    )
    await _file(staff, "e2", category="water", transcript="no water for two days", lang="en-IN")

    r = await staff.get("/tickets/export")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert r.headers["content-disposition"].startswith('attachment; filename="awaaz-tickets-')
    assert r.headers["cache-control"] == "no-store"

    book = _book(r.content)
    assert book.sheetnames == ["Tickets", "Reports"]
    tickets = {row["Ticket no."]: row for row in _rows(book["Tickets"])}
    assert len(tickets) == 2
    pothole = tickets[filed["ticket_number"]]
    assert pothole["Category"] == "Potholes & damaged roads"
    assert pothole["Status"] == "New"
    assert pothole["Injury"] == "Yes"
    assert pothole["Place said"] == "near Silk Board"
    assert pothole["Department"]  # routed
    assert pothole["Filed (IST)"] is not None  # a real date cell
    assert pothole["Resolved (IST)"] is None

    reports = {row["Ticket no."]: row for row in _rows(book["Reports"])}
    report = reports[filed["ticket_number"]]
    assert report["Language"] == "Hindi"
    assert report["What the citizen said"] == "सड़क पर बड़ा गड्ढा है"
    assert report["Caller"] == "•••• 3210"  # masked, as on the ticket page
    assert "9876543210" not in str(list(book["Reports"].values))


async def test_text_that_looks_like_a_formula_stays_text(staff):
    await _file(staff, "f1", transcript='=HYPERLINK("http://evil.example","click")')
    ws = _book((await staff.get("/tickets/export")).content)["Reports"]
    cell = ws.cell(row=2, column=8)
    assert cell.value == '=HYPERLINK("http://evil.example","click")'
    assert cell.data_type == "s"


async def test_export_uses_the_dashboard_filters(staff):
    await _file(staff, "n1", needs_review=True, place_text="somewhere")
    await _file(staff, "n2", category="garbage", lat=12.97, lng=77.6, location_source="gps")
    r = await staff.get("/tickets/export", params={"needs_review": "true"})
    rows = _rows(_book(r.content)["Tickets"])
    assert len(rows) == 1
    assert rows[0]["Needs a place"] == "Yes"
    bad = await staff.get("/tickets/export", params={"ward_number": 3})
    assert bad.status_code == 422  # a ward number needs its corporation, as on /tickets


async def test_resolved_tickets_show_days_to_resolve(staff, sessionmaker):
    filed = await _file(staff, "r1")
    async with sessionmaker.begin() as db:
        await db.execute(
            text(
                "UPDATE tickets SET status = 'resolved', created_at = now() - interval '3 days' "
                "WHERE id = :id"
            ),
            {"id": filed["ticket_id"]},
        )
        await db.execute(
            text("""
                INSERT INTO ticket_events
                    (ticket_id, kind, actor_kind, from_status, to_status, data)
                VALUES (:id, 'status_changed', 'officer', 'in_progress', 'resolved', '{}')
            """),
            {"id": filed["ticket_id"]},
        )
    row = _rows(_book((await staff.get("/tickets/export")).content)["Tickets"])[0]
    assert row["Status"] == "Resolved"
    assert row["Resolved (IST)"] is not None
    assert row["Days to resolve"] == 3.0
    assert row["Overdue"] == "No"  # resolved tickets are never overdue


async def test_ward_officer_exports_only_their_wards(client, staff, sessionmaker, create_officer):
    lat, lng = 12.97, 77.64
    async with sessionmaker.begin() as db:
        await db.execute(
            text("""
                INSERT INTO bengaluru_wards
                    (corporation, number, name, name_kn, boundary_version, source_url, boundary)
                VALUES
                  ('East', 1, 'Ward one', 'ಒಂದು', 'test', 'fixture',
                   ST_Multi(ST_MakeEnvelope(:lng - 0.01, :lat - 0.01, :lng + 0.01, :lat + 0.01,
                                            4326))),
                  ('East', 2, 'Ward two', 'ಎರಡು', 'test', 'fixture',
                   ST_Multi(ST_MakeEnvelope(:lng + 0.01, :lat - 0.01, :lng + 0.03, :lat + 0.01,
                                            4326)))
            """),
            {"lat": lat, "lng": lng},
        )
    mine = await _file(staff, "w1", lat=lat, lng=lng, location_source="map_pin")
    await _file(staff, "w2", lat=lat, lng=lng + 0.02, location_source="map_pin", category="water")
    await _file(staff, "w3", category="garbage")

    del client.headers["Authorization"]
    await create_officer("east1@example.in", PASSWORD, role="ward_officer", wards=(("East", 1),))
    r = await client.post(
        "/auth/officer/login", json={"email": "east1@example.in", "password": PASSWORD}
    )
    assert r.status_code == 200, r.text

    book = _book((await client.get("/tickets/export")).content)
    tickets = _rows(book["Tickets"])
    assert [t["Ticket no."] for t in tickets] == [mine["ticket_number"]]
    assert (tickets[0]["Corporation"], tickets[0]["Ward no."]) == ("East", 1)
    assert [r["Ticket no."] for r in _rows(book["Reports"])] == [mine["ticket_number"]]


async def test_callback_agents_cannot_export(client, create_officer):
    await create_officer("cb@example.in", PASSWORD, role="callback_agent")
    login = {"email": "cb@example.in", "password": PASSWORD}
    r = await client.post("/auth/officer/login", json=login)
    assert r.status_code == 200, r.text
    assert (await client.get("/tickets/export")).status_code == 403
