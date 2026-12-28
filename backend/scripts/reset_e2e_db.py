"""Recreate the end-to-end test database. Refuses any database whose name lacks "e2e"."""

import psycopg
from alembic import command
from alembic.config import Config
from sqlalchemy.engine import make_url

from app.core.config import get_settings
from app.core.ratelimit import get_redis

url = make_url(get_settings().database_url)
if "e2e" not in (url.database or ""):
    raise SystemExit(f"Refusing to reset database {url.database!r}")
admin = url.set(drivername="postgresql", database="postgres")
with psycopg.connect(admin.render_as_string(hide_password=False), autocommit=True) as conn:
    conn.execute(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)')
    conn.execute(f'CREATE DATABASE "{url.database}"')
command.upgrade(Config("alembic.ini"), "head")
get_redis().flushdb()
