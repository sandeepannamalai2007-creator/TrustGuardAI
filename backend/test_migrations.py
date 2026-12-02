"""Alembic migrations must produce exactly the schema the SQLAlchemy models expect."""
import os
import subprocess
import sys
from pathlib import Path

import sqlalchemy as sa
from database import Base

ROOT = Path(__file__).resolve().parent.parent


def test_migrations_match_models(tmp_path):
    db_url = f"sqlite:///{tmp_path / 'migrated.db'}"
    env = {**os.environ, "DATABASE_URL": db_url, "TRUSTGUARD_ENV": "development"}
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env,
                   check=True, capture_output=True)

    inspector = sa.inspect(sa.create_engine(db_url))
    migrated = {t: {c["name"] for c in inspector.get_columns(t)}
                for t in inspector.get_table_names() if t != "alembic_version"}
    models = {t.name: {c.name for c in t.columns} for t in Base.metadata.sorted_tables}
    assert migrated == models
