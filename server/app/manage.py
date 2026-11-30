"""Command-line tool for creating dashboard users.

    python -m app.manage add-user carer
    python -m app.manage set-password carer

The password is typed in at a hidden prompt (getpass), so it never appears
in the shell history or in a .env file. Only its hash is saved.
"""

from __future__ import annotations

import argparse
import getpass
import sys

from .config import load_settings
from .db import Database
from .passwords import MIN_PASSWORD_LENGTH, hash_password


def _ask_password() -> str:
    first = getpass.getpass(f"New password ({MIN_PASSWORD_LENGTH}+ characters): ")
    second = getpass.getpass("Type it again: ")
    if first != second:
        sys.exit("Passwords do not match.")
    return first


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.manage")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("add-user", "set-password"):
        cmd = sub.add_parser(name)
        cmd.add_argument("username")
    args = parser.parse_args(argv)

    settings = load_settings()
    db = Database(settings.database_path)
    try:
        password_hash = hash_password(_ask_password())
    except ValueError as exc:
        sys.exit(str(exc))

    if args.command == "add-user":
        try:
            db.add_user(args.username, password_hash)
        except Exception:
            sys.exit(f"User {args.username!r} already exists. Use set-password instead.")
        print(f"Added user {args.username!r}.")
    else:
        if not db.set_password(args.username, password_hash):
            sys.exit(f"No user called {args.username!r}.")
        print(f"Password changed for {args.username!r}.")


if __name__ == "__main__":
    main()
