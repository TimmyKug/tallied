"""The Alembic migrations build exactly the schema the models describe."""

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
