from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from core_api.settings import settings

EMAIL, PASSWORD = "officer@example.in", "correct horse battery"  # matches conftest
PHONE = "98450 12345"
BODY = {"session_id": "web_1", "caller_phone": "browser-demo", "category": "water"}


async def _login(client, email=EMAIL, password=PASSWORD):
    return await client.post("/auth/officer/login", json={"email": email, "password": password})


async def _citizen_token(client, phone=PHONE) -> str:
    sent = await client.post("/auth/citizen/otp", json={"phone": phone, "language": "hi-IN"})
    assert sent.status_code == 200, sent.text
    code = sent.json()["dev_code"]
    verified = await client.post("/auth/citizen/verify", json={"phone": phone, "code": code})
    assert verified.status_code == 200, verified.text
    return str(verified.json()["token"])


# ---------------------------------------------------------------- officers


async def test_officer_sign_in_and_out(client, create_officer):
    await create_officer()
    assert (await client.get("/tickets")).status_code == 401

    r = await _login(client, email="  Officer@Example.IN ")
    assert r.status_code == 200, r.text
    assert r.json()["email"] == EMAIL and r.json()["role"] == "supervisor"
    cookie = r.headers["set-cookie"]
    assert settings.session_cookie_name in cookie
    assert "HttpOnly" in cookie and "samesite=lax" in cookie.lower()

    assert (await client.get("/auth/officer/me")).json()["email"] == EMAIL
    assert (await client.get("/tickets")).status_code == 200

    assert (await client.post("/auth/officer/logout")).status_code == 204
    assert (await client.get("/auth/officer/me")).status_code == 401
    assert (await client.get("/tickets")).status_code == 401


async def test_session_token_is_stored_hashed(client, create_officer, sessionmaker):
    await create_officer()
    r = await _login(client)
    token = r.cookies[settings.session_cookie_name]
    async with sessionmaker() as s:
        stored = (await s.execute(text("SELECT token_hash FROM auth_sessions"))).scalar_one()
    assert stored != token and len(stored) == 64


async def test_wrong_password_and_unknown_email_look_the_same(client, create_officer):
    await create_officer()
    wrong = await _login(client, password="not the password")
    unknown = await _login(client, email="nobody@example.in")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


async def test_account_locks_after_repeated_failures(client, create_officer):
    await create_officer()
    for _ in range(settings.officer_max_failed_logins):
        assert (await _login(client, password="guess")).status_code == 401
    # Locked: even the right password is refused for now.
    assert (await _login(client)).status_code == 429


async def test_inactive_officer_cannot_sign_in(client, create_officer):
    await create_officer(active=False)
    assert (await _login(client)).status_code == 401


async def test_expired_officer_session_is_refused(client, create_officer, sessionmaker):
    await create_officer()
    await _login(client)
    async with sessionmaker() as s, s.begin():
        await s.execute(text("UPDATE auth_sessions SET expires_at = now() - interval '1 minute'"))
    assert (await client.get("/tickets")).status_code == 401


# ---------------------------------------------------------------- citizens


async def test_verified_citizen_files_under_their_own_number(client, count):
    token = await _citizen_token(client)
    r = await client.post(
        "/complaints",
        json=BODY,
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "web_1-final"},
    )
    assert r.status_code == 200, r.text
    # The body said "browser-demo"; the complaint carries the verified number instead.
    assert await count("complaints", "caller_phone = '+919845012345'") == 1

    ticket_id = r.json()["ticket_id"]
    mine = await client.get(
        f"/citizen/tickets/{ticket_id}", headers={"Authorization": f"Bearer {token}"}
    )
    assert mine.status_code == 200 and mine.json()["id"] == ticket_id

    other = await _citizen_token(client, phone="+91 70000 00001")
    theirs = await client.get(
        f"/citizen/tickets/{ticket_id}", headers={"Authorization": f"Bearer {other}"}
    )
    assert theirs.status_code == 404
    assert (await client.get(f"/citizen/tickets/{ticket_id}")).status_code == 401


async def test_citizen_cannot_borrow_a_call_sessions_number(client, count):
    # The call-session lookup for "unknown" callers is for the voice agent only.
    answer = await client.post(
        "/telephony/vobiz/answer", data={"CallUUID": "vz-9", "From": "919000000009"}
    )
    sid = answer.text.split("session=")[1].split("&")[0]
    token = await _citizen_token(client)
    r = await client.post(
        "/complaints",
        json=BODY | {"session_id": sid, "caller_phone": "unknown"},
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "borrow"},
    )
    assert r.status_code == 200, r.text
    assert await count("complaints", "caller_phone = '+919845012345'") == 1
    assert await count("complaints", "caller_phone = '919000000009'") == 0


async def test_otp_response_masks_the_number(client):
    sent = await client.post("/auth/citizen/otp", json={"phone": "09845012345"})
    assert sent.json()["phone"] == "+91 98•••••345"


async def test_invalid_phone_rejected(client):
    for phone in ["12345", "5845012345", "+1 415 555 0100"]:
        r = await client.post("/auth/citizen/otp", json={"phone": phone})
        assert r.status_code == 422, phone


async def test_resend_is_throttled(client):
    assert (await client.post("/auth/citizen/otp", json={"phone": PHONE})).status_code == 200
    again = await client.post("/auth/citizen/otp", json={"phone": PHONE})
    assert again.status_code == 429 and "wait" in again.json()["detail"]


async def test_hourly_limit(client, sessionmaker):
    for _ in range(settings.otp_max_per_hour):
        assert (await client.post("/auth/citizen/otp", json={"phone": PHONE})).status_code == 200
        async with sessionmaker() as s, s.begin():  # step past the resend wait
            await s.execute(
                text("UPDATE phone_verifications SET created_at = created_at - interval '1 minute'")
            )
    r = await client.post("/auth/citizen/otp", json={"phone": PHONE})
    assert r.status_code == 429 and "Too many" in r.json()["detail"]


async def test_wrong_codes_burn_the_code(client):
    sent = await client.post("/auth/citizen/otp", json={"phone": PHONE})
    code = sent.json()["dev_code"]
    wrong = "000000" if code != "000000" else "111111"
    for attempt in range(1, settings.otp_max_attempts + 1):
        r = await client.post("/auth/citizen/verify", json={"phone": PHONE, "code": wrong})
        assert r.status_code == (429 if attempt == settings.otp_max_attempts else 400)
    late = await client.post("/auth/citizen/verify", json={"phone": PHONE, "code": code})
    assert late.status_code == 400 and "expired" in late.json()["detail"]


async def test_expired_code_rejected(client, sessionmaker):
    sent = await client.post("/auth/citizen/otp", json={"phone": PHONE})
    async with sessionmaker() as s, s.begin():
        await s.execute(text("UPDATE phone_verifications SET expires_at = now()"))
    r = await client.post(
        "/auth/citizen/verify", json={"phone": PHONE, "code": sent.json()["dev_code"]}
    )
    assert r.status_code == 400


async def test_code_works_once(client):
    sent = await client.post("/auth/citizen/otp", json={"phone": PHONE})
    payload = {"phone": PHONE, "code": sent.json()["dev_code"]}
    assert (await client.post("/auth/citizen/verify", json=payload)).status_code == 200
    assert (await client.post("/auth/citizen/verify", json=payload)).status_code == 400


async def test_expired_citizen_token_cannot_file(client, sessionmaker, count):
    token = await _citizen_token(client)
    async with sessionmaker() as s, s.begin():
        await s.execute(
            text("UPDATE auth_sessions SET expires_at = :t"),
            {"t": datetime.now(UTC) - timedelta(seconds=1)},
        )
    r = await client.post(
        "/complaints",
        json=BODY,
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "late"},
    )
    assert r.status_code == 401
    assert await count("complaints") == 0


async def test_citizen_token_is_not_an_officer_session(client):
    token = await _citizen_token(client)
    r = await client.get("/tickets", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


async def test_code_not_echoed_unless_enabled(client, monkeypatch):
    monkeypatch.setattr(settings, "auth_otp_echo", False)
    sent = await client.post("/auth/citizen/otp", json={"phone": PHONE})
    assert sent.status_code == 200 and sent.json()["dev_code"] is None
