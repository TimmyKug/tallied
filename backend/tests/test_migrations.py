"""The Alembic migrations build exactly the schema the models describe."""

from datetime import date
from decimal import Decimal

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from tallied.cli import _alembic_config
from tallied.db import Base, get_engine


def test_migrations_match_models():
    url = make_url(str(get_engine().url.render_as_string(hide_password=False)))
    name = f"{url.database}_migrations"
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}"'))
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    target = url.set(database=name)
    try:
        cfg = _alembic_config()
        cfg.set_main_option(
            "sqlalchemy.url", target.render_as_string(hide_password=False).replace("%", "%%")
        )
        command.upgrade(cfg, "head")
        engine = create_engine(target)
        with engine.connect() as conn:
            ctx = MigrationContext.configure(conn, opts={"compare_type": True})
            diff = compare_metadata(ctx, Base.metadata)
        engine.dispose()
        assert diff == [], f"models and migrations differ: {diff}"
        command.downgrade(cfg, "base")
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def test_accounts_without_a_currency_get_one():
    """0013: XXX becomes the currency of the account's bookings, else the main one."""
    from importlib import import_module
    from unittest.mock import patch

    from sqlalchemy.orm import Session

    from tallied.db.models import Account, AccountType, User
    from tallied.domain.ledger import SplitSpec, create_group

    migration = import_module("tallied.migrations.versions.0013_no_currency")
    with Session(get_engine()) as db:
        user = User(username="u", name="U", password_hash="x", currency="CHF")
        db.add(user)
        db.flush()
        used, empty = (
            Account(user_id=user.id, type=AccountType.ASSET, name=n, currency="XXX")
            for n in ("Used", "Empty")
        )
        db.add_all([used, empty])
        db.flush()
        txs = [
            create_group(
                db,
                user.id,
                [
                    SplitSpec(
                        date=date(2026, 1, 1),
                        amount=Decimal(1),
                        source_id=used.id,
                        destination_name="Shop",
                        currency=c,
                    )
                ],
            ).splits[0]
            for c in ("EUR", "EUR", "USD", "XXX")
        ]
        with patch.object(migration, "op") as op:
            op.execute.side_effect = lambda sql: db.execute(text(sql))
            migration.upgrade()
        db.commit()
        db.expire_all()
        assert (used.currency, empty.currency) == ("EUR", "CHF")
        assert [t.currency for t in txs] == ["EUR", "EUR", "USD", "EUR"]
