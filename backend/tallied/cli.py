"""Command line: `tallied serve | worker | migrate | create-user | create-token | gen-key | mcp`."""

from __future__ import annotations

import argparse
import getpass
import logging
import os
import sys
from pathlib import Path


def _alembic_config():
    from alembic.config import Config

    from tallied.config import get_settings

    here = Path(__file__).parent
    cfg = Config()
    cfg.set_main_option("script_location", str(here / "migrations"))
    cfg.set_main_option("sqlalchemy.url", get_settings().database_url.replace("%", "%%"))
    return cfg


def cmd_migrate(args: argparse.Namespace) -> None:
    from alembic import command

    command.upgrade(_alembic_config(), args.revision)
    print(f"database migrated to {args.revision}")


def cmd_revision(args: argparse.Namespace) -> None:
    from alembic import command

    command.revision(_alembic_config(), message=args.message, autogenerate=args.autogenerate)


def cmd_serve(args: argparse.Namespace) -> None:
    import uvicorn

    if args.migrate:
        cmd_migrate(argparse.Namespace(revision="head"))
    uvicorn.run(
        "tallied.api.app:create_app",
        factory=True,
        host=args.host,
        port=args.port,
        proxy_headers=True,
        forwarded_allow_ips=args.forwarded_allow_ips,
        log_level=args.log_level,
    )


def cmd_worker(args: argparse.Namespace) -> None:
    from tallied.worker.queue import run_forever

    run_forever()


def cmd_gen_key(args: argparse.Namespace) -> None:
    from tallied.security import generate_secret_key

    print(generate_secret_key())


def _user(db, username: str):
    from sqlalchemy import select

    from tallied.db.models import User

    user = db.scalar(select(User).where(User.username == username.lower()))
    if user is None:
        sys.exit(f"no user {username}")
    return user


def cmd_create_user(args: argparse.Namespace) -> None:
    from sqlalchemy import select

    from tallied.db import get_sessionmaker
    from tallied.db.models import User
    from tallied.domain.defaults import seed_user
    from tallied.security import hash_password

    password = args.password or os.environ.get("TALLIED_NEW_PASSWORD")
    if not password and not args.no_password:
        password = getpass.getpass("Password (min. 10 characters): ")
    if password is not None and len(password) < 10:
        sys.exit("password too short")
    from tallied.api.schemas import check_login

    try:
        args.username = check_login(args.username)
    except ValueError as e:
        sys.exit(str(e))
    with get_sessionmaker()() as db:
        if db.scalar(select(User).where(User.username == args.username.lower())):
            if args.exist_ok:
                print(f"user {args.username} exists")
                return
            sys.exit(f"user {args.username} exists")
        user = User(
            username=args.username.lower(),
            name=args.name or "",
            is_admin=args.admin,
            password_hash=hash_password(password) if password else None,
            settings={},
        )
        db.add(user)
        db.flush()
        seed_user(db, user)
        db.commit()
        print(f"created user {user.username} (id {user.id})")


def cmd_set_channel(args: argparse.Namespace) -> None:
    """Upsert a notification channel, so deployments can declare them."""
    from sqlalchemy import select

    from tallied.db import get_sessionmaker
    from tallied.db.models import NotificationChannel
    from tallied.notify.events import EVENT_TYPES

    events = [e for e in args.events.split(",") if e]
    unknown = [e for e in events if e not in EVENT_TYPES]
    if unknown:
        sys.exit(f"unknown event types: {', '.join(unknown)} (known: {', '.join(EVENT_TYPES)})")
    config: dict[str, object] = {"url": args.url}
    if args.token_file:
        config["token"] = Path(args.token_file).read_text().strip()
    if args.secret_file:
        config["secret"] = Path(args.secret_file).read_text().strip()
    if args.priority:
        config["priority"] = args.priority
    with get_sessionmaker()() as db:
        user = _user(db, args.username)
        ch = db.scalar(
            select(NotificationChannel).where(
                NotificationChannel.user_id == user.id, NotificationChannel.name == args.name
            )
        )
        if ch is None:
            ch = NotificationChannel(user_id=user.id, name=args.name)
            db.add(ch)
        ch.kind = args.kind
        ch.config = config
        ch.events = events
        ch.enabled = not args.disabled
        db.commit()
        print(f"channel {args.name!r} ({args.kind}) set for {user.username}")


def cmd_rename_user(args: argparse.Namespace) -> None:
    """Change a username. With --if-exists, a missing old login is fine."""
    from sqlalchemy import select

    from tallied.api.schemas import check_login
    from tallied.db import get_sessionmaker
    from tallied.db.models import User

    try:
        new = check_login(args.new)
    except ValueError as e:
        sys.exit(str(e))
    with get_sessionmaker()() as db:
        user = db.scalar(select(User).where(User.username == args.old.strip().lower()))
        if not user:
            if args.if_exists:
                print(f"no user {args.old}; nothing to rename")
                return
            sys.exit(f"no user {args.old}")
        if db.scalar(select(User).where(User.username == new)):
            sys.exit(f"{new} is taken")
        user.username = new
        db.commit()
        print(f"renamed {args.old} to {new}")


def cmd_set_password(args: argparse.Namespace) -> None:
    """Set a new password (from TALLIED_NEW_PASSWORD or a prompt) and sign them out."""
    from sqlalchemy import delete, select

    from tallied.db import get_sessionmaker
    from tallied.db.models import Session as UserSession
    from tallied.db.models import User
    from tallied.oauth.grants import end_all
    from tallied.security import hash_password

    password = os.environ.get("TALLIED_NEW_PASSWORD") or getpass.getpass(
        "New password (min. 10 characters): "
    )
    if len(password) < 10:
        sys.exit("password too short")
    with get_sessionmaker()() as db:
        user = db.scalar(select(User).where(User.username == args.username.strip().lower()))
        if not user:
            sys.exit(f"no user {args.username}")
        user.password_hash = hash_password(password)
        db.execute(delete(UserSession).where(UserSession.user_id == user.id))
        end_all(db, user.id)
        db.commit()
        print(f"new password set for {user.username}")


def cmd_make_admin(args: argparse.Namespace) -> None:
    from sqlalchemy import select

    from tallied.db import get_sessionmaker
    from tallied.db.models import User

    with get_sessionmaker()() as db:
        user = db.scalar(select(User).where(User.username == args.username.strip().lower()))
        if not user:
            sys.exit(f"no user {args.username}")
        user.is_admin = not args.off
        db.commit()
        print(f"{user.username} is {'an admin' if user.is_admin else 'no longer an admin'}")


def cmd_delete_user(args: argparse.Namespace) -> None:
    from sqlalchemy import select

    from tallied.db import get_sessionmaker
    from tallied.db.models import User
    from tallied.domain.wipe import delete_user

    with get_sessionmaker()() as db:
        user = db.scalar(select(User).where(User.username == args.username.lower()))
        if not user:
            sys.exit(f"no user {args.username}")
        if not args.yes:
            answer = input(
                f"Delete {user.username} and all their data? Type the username to confirm: "
            )
            if answer.strip().lower() != user.username:
                sys.exit("not deleted")
        delete_user(db, user.id)
        db.commit()
        print(f"deleted user {user.username}")


def cmd_create_token(args: argparse.Namespace) -> None:
    """Create an API token. With --output, write it to a file (mode 600) for IaC."""
    from sqlalchemy import select

    from tallied.db import get_sessionmaker
    from tallied.db.models import ApiToken
    from tallied.security import SCOPES, hash_token, new_token

    scopes = sorted(set(args.scopes.split(",")))
    unknown = [s for s in scopes if s not in SCOPES]
    if unknown:
        sys.exit(f"unknown scopes: {', '.join(unknown)} (known: {', '.join(SCOPES)})")
    with get_sessionmaker()() as db:
        user = _user(db, args.username)
        existing = db.scalar(
            select(ApiToken).where(ApiToken.user_id == user.id, ApiToken.name == args.name)
        )
        if existing is not None:
            if not args.replace:
                if args.output and Path(args.output).exists():
                    print(f"token {args.name!r} exists; keeping {args.output}")
                    return
                sys.exit(f"token {args.name!r} exists (use --replace)")
            db.delete(existing)
            db.flush()
        token = new_token("tld")
        db.add(
            ApiToken(
                user_id=user.id,
                name=args.name,
                token_hash=hash_token(token),
                prefix=token[:12],
                scopes=scopes,
            )
        )
        db.commit()
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(token + "\n")
        print(f"token {args.name!r} written to {out}")
    else:
        print(token)


def cmd_demo(args: argparse.Namespace) -> None:
    from tallied.db import get_sessionmaker
    from tallied.demo import DEMO_PASSWORD, DEMO_USER, create_demo

    with get_sessionmaker()() as db:
        create_demo(db, months=args.months)
    print(f"demo data created: log in as {DEMO_USER} / {DEMO_PASSWORD}")


def cmd_mcp(args: argparse.Namespace) -> None:
    from tallied.mcp.server import main as mcp_main

    mcp_main(args)


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(
        level=os.environ.get("TALLIED_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    p = argparse.ArgumentParser(prog="tallied", description="Your finances, tallied.")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("serve", help="run the web app and API")
    s.add_argument("--host", default=os.environ.get("TALLIED_HOST", "127.0.0.1"))
    s.add_argument("--port", type=int, default=int(os.environ.get("TALLIED_PORT", "8000")))
    s.add_argument("--forwarded-allow-ips", default="127.0.0.1")
    s.add_argument("--log-level", default="info")
    s.add_argument("--migrate", action="store_true", help="run migrations first")
    s.set_defaults(func=cmd_serve)

    s = sub.add_parser("worker", help="run background jobs (bank sync, notifications, checks)")
    s.set_defaults(func=cmd_worker)

    s = sub.add_parser("migrate", help="create or upgrade the database schema")
    s.add_argument("revision", nargs="?", default="head")
    s.set_defaults(func=cmd_migrate)

    s = sub.add_parser("revision", help="(development) create a new migration")
    s.add_argument("-m", "--message", required=True)
    s.add_argument("--autogenerate", action="store_true", help="diff models against the database")
    s.set_defaults(func=cmd_revision)

    s = sub.add_parser("gen-key", help="print a new secret key for TALLIED_SECRET_KEY")
    s.set_defaults(func=cmd_gen_key)

    s = sub.add_parser("create-user", help="create a user")
    s.add_argument("username")
    s.add_argument("--name")
    s.add_argument("--password", help="(or TALLIED_NEW_PASSWORD; prompted if missing)")
    s.add_argument(
        "--no-password",
        action="store_true",
        help="no password: the account can only be used through API tokens",
    )
    s.add_argument("--admin", action="store_true")
    s.add_argument("--exist-ok", action="store_true", help="succeed if the user exists")
    s.set_defaults(func=cmd_create_user)

    s = sub.add_parser("set-channel", help="create or update a notification channel (for IaC)")
    s.add_argument("username")
    s.add_argument("--name", required=True, help="the channel is matched by user and name")
    s.add_argument("--kind", choices=["ntfy", "webhook"], required=True)
    s.add_argument("--url", required=True, help="ntfy: server/topic; webhook: endpoint")
    s.add_argument("--token-file", help="ntfy access token (read from this file)")
    s.add_argument("--secret-file", help="webhook signing secret (read from this file)")
    s.add_argument("--priority", type=int, choices=range(1, 6), help="ntfy priority 1-5")
    s.add_argument("--events", default="", help="comma-separated event types; empty: all")
    s.add_argument("--disabled", action="store_true")
    s.set_defaults(func=cmd_set_channel)

    s = sub.add_parser("rename-user", help="change a user's username")
    s.add_argument("old")
    s.add_argument("new")
    s.add_argument("--if-exists", action="store_true", help="succeed if OLD doesn't exist")
    s.set_defaults(func=cmd_rename_user)

    s = sub.add_parser("set-password", help="set a user's password (signs them out)")
    s.add_argument("username")
    s.set_defaults(func=cmd_set_password)

    s = sub.add_parser("make-admin", help="make a user an admin (or not, with --off)")
    s.add_argument("username")
    s.add_argument("--off", action="store_true")
    s.set_defaults(func=cmd_make_admin)

    s = sub.add_parser("delete-user", help="delete a user and all their data")
    s.add_argument("username")
    s.add_argument("--yes", action="store_true", help="don't ask for confirmation")
    s.set_defaults(func=cmd_delete_user)

    s = sub.add_parser("create-token", help="create an API token for a user")
    s.add_argument("username")
    s.add_argument("--name", required=True)
    s.add_argument("--scopes", default="read", help="comma-separated, e.g. read,write:annotations")
    s.add_argument("--output", help="write the token to this file instead of printing it")
    s.add_argument("--replace", action="store_true", help="replace an existing token")
    s.set_defaults(func=cmd_create_token)

    s = sub.add_parser("demo", help="create a demo user with a year of synthetic data")
    s.add_argument("--months", type=int, default=14)
    s.set_defaults(func=cmd_demo)

    s = sub.add_parser("mcp", help="run the MCP server (stdio, or --http)")
    s.add_argument("--url", default=os.environ.get("TALLIED_URL", "http://127.0.0.1:8000"))
    s.add_argument("--token-file", default=os.environ.get("TALLIED_TOKEN_FILE"))
    s.add_argument("--http", action="store_true", help="serve streamable HTTP instead of stdio")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    s.set_defaults(func=cmd_mcp)

    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
