"""Admin commands for officer accounts.

    python -m core_api.manage create-officer --email asha@example.in --name "Asha Rao" [--admin]
    python -m core_api.manage reset-password --email asha@example.in
    python -m core_api.manage deactivate --email asha@example.in

The password is read from the terminal, or from stdin with --password-stdin.
In Docker: docker compose exec core_api python -m core_api.manage create-officer ...
"""

import argparse
import asyncio
import getpass
import sys

from sqlalchemy import delete, select

from core_api.db.models import AuthSession, Officer
from core_api.db.session import SessionLocal, engine
from core_api.modules.auth.security import MIN_PASSWORD_LENGTH, hash_password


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


async def _run(args: argparse.Namespace) -> None:
    email = args.email.strip().lower()
    try:
        async with SessionLocal() as db, db.begin():
            officer = (
                await db.execute(select(Officer).where(Officer.email == email))
            ).scalar_one_or_none()
            if args.command == "create-officer":
                if officer is not None:
                    sys.exit(f"An officer with email {email} already exists")
                password = _read_password(args.password_stdin)
                db.add(
                    Officer(
                        email=email,
                        name=args.name,
                        password_hash=hash_password(password),
                        role="admin" if args.admin else "officer",
                    )
                )
                print(f"Created {'admin' if args.admin else 'officer'} {email}")
                return
            if officer is None:
                sys.exit(f"No officer with email {email}")
            if args.command == "reset-password":
                officer.password_hash = hash_password(_read_password(args.password_stdin))
                officer.failed_logins, officer.locked_until = 0, None
            else:
                officer.is_active = False
            # Either way, end the officer's existing sessions.
            await db.execute(delete(AuthSession).where(AuthSession.officer_id == officer.id))
            done = "Password reset" if args.command == "reset-password" else "Deactivated"
            print(f"{done}: {email}")
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m core_api.manage")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create-officer", help="add an officer account")
    create.add_argument("--email", required=True)
    create.add_argument("--name", required=True)
    create.add_argument("--admin", action="store_true")
    create.add_argument("--password-stdin", action="store_true")
    reset = sub.add_parser("reset-password", help="set a new password and end sessions")
    reset.add_argument("--email", required=True)
    reset.add_argument("--password-stdin", action="store_true")
    deactivate = sub.add_parser("deactivate", help="block sign-in and end sessions")
    deactivate.add_argument("--email", required=True)
    asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    main()
