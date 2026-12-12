"""Admin commands for officer accounts.

    python -m core_api.manage create-officer --email asha@example.in --name "Asha Rao" \
        --role ward_officer --ward East:47 --ward East:45
    python -m core_api.manage set-role --email asha@example.in --role supervisor
    python -m core_api.manage set-wards --email asha@example.in --ward East:47
    python -m core_api.manage reset-password --email asha@example.in
    python -m core_api.manage deactivate --email asha@example.in
    python -m core_api.manage demo-team            # demo accounts, one password for all

Roles: admin, supervisor (every ward), ward_officer (own wards), callback_agent (callbacks).
The password is read from the terminal, or from stdin with --password-stdin.
In Docker: docker compose exec core_api python -m core_api.manage create-officer ...
"""

import argparse
import asyncio
import getpass
import sys

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.models import OfficerRole
from core_api.db.models import AuthSession, BengaluruWard, Officer, OfficerWard
from core_api.db.session import SessionLocal, engine
from core_api.modules.auth.security import MIN_PASSWORD_LENGTH, hash_password
from core_api.ward_import import parse_pilot_ward

DEMO_DOMAIN = "demo.awaazsetu.in"


def _read_password(from_stdin: bool) -> str:
    if from_stdin:
        password = sys.stdin.readline().rstrip("\n")
    else:
        password = getpass.getpass("Password: ")
        if getpass.getpass("Repeat password: ") != password:
            sys.exit("Passwords do not match")
    if len(password) < MIN_PASSWORD_LENGTH:
        sys.exit(f"Use at least {MIN_PASSWORD_LENGTH} characters")
    return password


async def _set_wards(db: AsyncSession, officer: Officer, wards: set[tuple[str, int]]) -> None:
    rows = await db.execute(select(BengaluruWard.corporation, BengaluruWard.number))
    if unknown := sorted(wards - {(c, n) for c, n in rows}):
        sys.exit("Unknown wards (import the ward boundaries first?): " + str(unknown))
    await db.execute(delete(OfficerWard).where(OfficerWard.officer_id == officer.id))
    db.add_all(OfficerWard(officer_id=officer.id, corporation=c, number=n) for c, n in wards)


async def _end_sessions(db: AsyncSession, officer: Officer) -> None:
    await db.execute(delete(AuthSession).where(AuthSession.officer_id == officer.id))


async def _demo_team(db: AsyncSession, password: str) -> None:
    """A supervisor, a callback agent, and one ward officer per corporation covering the
    wards that contain a known landmark (so a caller who names one reaches an officer)."""
    rows = await db.execute(
        text("""
            SELECT DISTINCT w.corporation, w.number
            FROM bengaluru_wards w
            JOIN landmarks l ON l.kind = 'landmark' AND ST_Covers(w.boundary, geometry(l.location))
            ORDER BY w.corporation, w.number
        """)
    )
    by_corporation: dict[str, set[tuple[str, int]]] = {}
    for corporation, number in rows:
        by_corporation.setdefault(corporation, set()).add((corporation, number))
    if not by_corporation:
        sys.exit("No wards contain a landmark: import the ward boundaries first")

    team: list[tuple[str, str, OfficerRole, set[tuple[str, int]]]] = [
        ("supervisor", "Demo Supervisor", OfficerRole.SUPERVISOR, set()),
        ("callbacks", "Demo Callback Agent", OfficerRole.CALLBACK_AGENT, set()),
    ] + [
        (f"{c.lower()}.officer", f"Demo Ward Officer, Bengaluru {c}", OfficerRole.WARD_OFFICER, w)
        for c, w in sorted(by_corporation.items())
    ]
    hashed = hash_password(password)
    for local, name, role, wards in team:
        email = f"{local}@{DEMO_DOMAIN}"
        officer = (
            await db.execute(select(Officer).where(Officer.email == email))
        ).scalar_one_or_none()
        if officer is None:
            officer = Officer(email=email, name=name, password_hash=hashed, role=role.value)
            db.add(officer)
            await db.flush()
        else:
            officer.name, officer.role, officer.password_hash = name, role.value, hashed
            officer.is_active, officer.failed_logins, officer.locked_until = True, 0, None
            await _end_sessions(db, officer)
        await _set_wards(db, officer, wards)
        covers = ", ".join(f"{c} {n}" for c, n in sorted(wards)) if wards else "-"
        print(f"{email:38} {role.value:15} wards: {covers}")


async def _run(args: argparse.Namespace) -> None:
    try:
        async with SessionLocal() as db, db.begin():
            if args.command == "demo-team":
                await _demo_team(db, _read_password(args.password_stdin))
                return
            email = args.email.strip().lower()
            officer = (
                await db.execute(select(Officer).where(Officer.email == email))
            ).scalar_one_or_none()
            if args.command == "create-officer":
                if officer is not None:
                    sys.exit(f"An officer with email {email} already exists")
                role = OfficerRole.ADMIN if args.admin else OfficerRole(args.role)
                password = _read_password(args.password_stdin)
                officer = Officer(
                    email=email,
                    name=args.name,
                    password_hash=hash_password(password),
                    role=role.value,
                )
                db.add(officer)
                await db.flush()
                await _set_wards(db, officer, set(args.ward or []))
                print(f"Created {role.value} {email}")
                return
            if officer is None:
                sys.exit(f"No officer with email {email}")
            if args.command == "set-role":
                officer.role = OfficerRole(args.role).value
                await _end_sessions(db, officer)  # the new role applies from the next sign-in
                print(f"{email} is now {officer.role}")
                return
            if args.command == "set-wards":
                await _set_wards(db, officer, set(args.ward or []))
                print(f"{email} covers {len(args.ward or [])} wards")
                return
            if args.command == "reset-password":
                officer.password_hash = hash_password(_read_password(args.password_stdin))
                officer.failed_logins, officer.locked_until = 0, None
            else:
                officer.is_active = False
            # Either way, end the officer's existing sessions.
            await _end_sessions(db, officer)
            done = "Password reset" if args.command == "reset-password" else "Deactivated"
            print(f"{done}: {email}")
    finally:
        await engine.dispose()


def main() -> None:
    roles = [role.value for role in OfficerRole]
    ward_help = "a ward as Corporation:number, e.g. East:47 (repeat for more)"
    parser = argparse.ArgumentParser(prog="python -m core_api.manage")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create-officer", help="add an officer account")
    create.add_argument("--email", required=True)
    create.add_argument("--name", required=True)
    create.add_argument("--role", choices=roles, default=OfficerRole.WARD_OFFICER.value)
    create.add_argument("--admin", action="store_true", help="same as --role admin")
    create.add_argument("--ward", action="append", type=parse_pilot_ward, help=ward_help)
    create.add_argument("--password-stdin", action="store_true")
    set_role = sub.add_parser("set-role", help="change an officer's role and end sessions")
    set_role.add_argument("--email", required=True)
    set_role.add_argument("--role", choices=roles, required=True)
    set_wards = sub.add_parser("set-wards", help="replace the wards an officer covers")
    set_wards.add_argument("--email", required=True)
    set_wards.add_argument("--ward", action="append", type=parse_pilot_ward, help=ward_help)
    reset = sub.add_parser("reset-password", help="set a new password and end sessions")
    reset.add_argument("--email", required=True)
    reset.add_argument("--password-stdin", action="store_true")
    deactivate = sub.add_parser("deactivate", help="block sign-in and end sessions")
    deactivate.add_argument("--email", required=True)
    demo = sub.add_parser("demo-team", help=f"create or refresh the demo accounts @{DEMO_DOMAIN}")
    demo.add_argument("--password-stdin", action="store_true")
    asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    main()
