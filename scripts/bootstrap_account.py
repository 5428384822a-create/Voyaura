"""Initialize a local existing owner's password without taking over by registration.
Password is read from a protected file or hidden prompt, never command arguments.
"""

import argparse
import getpass
import os
import sys
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".local/api.env")
    parser.add_argument("--username", required=True)
    parser.add_argument("--password-file", type=Path)
    parser.add_argument("--operator", action="store_true")
    parser.add_argument(
        "--reset-password",
        action="store_true",
        help="Explicit local operator recovery; revokes all old sessions",
    )
    args = parser.parse_args()
    profile = {k: v for k, v in dotenv_values(args.env_file).items() if v is not None}
    os.environ.update(profile)
    sys.path.insert(0, str(ROOT))  # Docker image copies app/ directly under /app.
    sys.path.insert(0, str(ROOT / "api"))
    from app.accounts import initialize_password
    from app.database import SessionLocal
    from app.maintenance import admitted_write, validate_binding

    password = (
        args.password_file.read_text(encoding="utf-8").rstrip("\r\n")
        if args.password_file
        else getpass.getpass("New private password: ")
    )
    if not 12 <= len(password) <= 128:
        parser.error("Use a 12–128 character password")
    with SessionLocal() as db:
        validate_binding(db)
        with admitted_write(db, "POST"):
            initialize_password(
                db,
                args.username,
                password,
                reset=args.reset_password,
                operator=args.operator,
            )
    print(
        "Existing owner password initialized locally; data retained, old sessions revoked. No password was printed."
    )


if __name__ == "__main__":
    main()
