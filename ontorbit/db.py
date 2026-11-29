import os
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .contracts.model import STARTER


def connect(**options):
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row, **options)


def uid():
    return uuid4().hex


def data_dir():
    return Path(os.getenv("DATA_DIR", "/data"))


def initialize():
    with connect() as db:
        db.execute(Path(__file__).with_name("schema.sql").read_text())
        db.execute(
            "INSERT INTO ontology(version, definition) VALUES (1,%s) ON CONFLICT DO NOTHING",
            (Jsonb(STARTER.model_dump(mode="json", exclude_defaults=True)),),
        )


def workspace(db, *, lock=False):
    return db.execute("SELECT * FROM workspace WHERE id=1" + (" FOR UPDATE" if lock else "")).fetchone()


def current_model(db):
    return db.execute(
        "SELECT version, definition, created_at FROM ontology ORDER BY version DESC LIMIT 1"
    ).fetchone()


def queue(db, revision_id, kind, version=0, trigger=""):
    db.execute(
        """INSERT INTO jobs(revision_id,kind,version,trigger_kind) VALUES (%s,%s,%s,%s)
                  ON CONFLICT(revision_id,kind,version) DO UPDATE SET
                    rerun=(jobs.status='running'),status=CASE WHEN jobs.status='running' THEN 'running' ELSE 'queued' END,
                    detail='',updated_at=now(),trigger_kind=EXCLUDED.trigger_kind""",
        (revision_id, kind, version, trigger),
    )
