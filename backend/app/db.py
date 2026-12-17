from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from sqlalchemy import (JSON, Boolean, Column, Index, Integer, MetaData, Numeric, String,
                        Table, UniqueConstraint, create_engine, select, update)

metadata = MetaData()


def identifier():
    return uuid4().hex


def table(name, *columns):
    return Table(name, metadata, Column("id", String(32), primary_key=True), *columns,
                 mysql_engine="InnoDB", mysql_charset="utf8mb4")


scopes = table("dataset_scope", Column("snapshot_id", String(32)), Column("currency", String(3)),
               Column("entities", JSON))
uploads = table("upload_batch", Column("scope", String(32), nullable=False),
                Column("kind", String(10), nullable=False), Column("digest", String(64), nullable=False),
                Column("filename", String(255), nullable=False), Column("currency", String(3), nullable=False),
                Column("status", String(20), nullable=False), Column("preview", JSON),
                UniqueConstraint("scope", "kind", "digest", "currency"))
snapshots = table("report_snapshot", Column("scope", String(32), nullable=False), Column("manifest", JSON))
variances = table("variance", Column("scope", String(32), nullable=False),
                  Column("snapshot_id", String(32), nullable=False), Column("period", String(6), nullable=False),
                  Column("customer_id", String(32), nullable=False), Column("direction", String(12)),
                  Column("material", Boolean, nullable=False), Column("gap", Numeric(24, 8)),
                  Column("magnitude", Numeric(24, 8)), Column("data", JSON), Column("approval_id", String(32)),
                  UniqueConstraint("snapshot_id", "period", "customer_id"))
Index("ix_variance_filters", variances.c.snapshot_id, variances.c.period, variances.c.direction, variances.c.material)
jobs = table("job", Column("scope", String(32), nullable=False), Column("kind", String(20), nullable=False),
             Column("run_key", String(64), nullable=False, unique=True), Column("payload", JSON),
             Column("status", String(20), nullable=False), Column("scheduled", Integer, nullable=False),
             Column("lease", Integer), Column("token", String(32)), Column("attempt", Integer, nullable=False),
             Column("result", JSON))
workers = table("worker_heartbeat", Column("seen_at", Integer, nullable=False))
Index("ix_job_claim", jobs.c.status, jobs.c.scheduled)
investigations = table("investigation", Column("scope", String(32), nullable=False),
                       Column("variance_id", String(32), nullable=False), Column("cutoff", String(10), nullable=False),
                       Column("mode", String(15), nullable=False), Column("job_id", String(32), nullable=False),
                       Column("generation", Integer, nullable=False, server_default="0"), Column("result", JSON))
evidence = table("evidence_chunk", Column("scope", String(32), nullable=False), Column("data", JSON))
reviews = table("review_event", Column("scope", String(32), nullable=False),
                Column("variance_id", String(32), nullable=False), Column("draft_id", String(32), nullable=False),
                Column("request_key", String(120), nullable=False), Column("data", JSON),
                UniqueConstraint("scope", "request_key"))


def get(conn, target, key, lock=False):
    query = select(target).where(target.c.id == key)
    return conn.execute(query.with_for_update() if lock else query).mappings().first()


class Store:
    def __init__(self, url, files):
        self.engine = create_engine(url, pool_pre_ping=True)
        self.files = Path(files)
        self.files.mkdir(parents=True, exist_ok=True)
        if self.engine.dialect.name == "sqlite":
            from sqlalchemy import event

            @event.listens_for(self.engine, "connect")
            def configure_sqlite(connection, _):
                connection.execute("PRAGMA busy_timeout=10000")
                connection.execute("PRAGMA journal_mode=WAL")

    @contextmanager
    def transaction(self):
        with self.engine.connect() as conn:
            if conn.dialect.name == "sqlite":
                conn.exec_driver_sql("BEGIN IMMEDIATE")
            else:
                conn.begin()
            try:
                yield conn
                conn.commit()
            except BaseException:
                conn.rollback()
                raise

    def initialize(self):
        metadata.create_all(self.engine)

    def ensure_scope(self, name="demo"):
        with self.transaction() as conn:
            if get(conn, scopes, name) is None:
                conn.execute(scopes.insert().values(id=name))

    def active(self, conn, name="demo", lock=False):
        return get(conn, scopes, name, lock=lock)

    def configure_scope(self, entities, name="demo"):
        with self.transaction() as conn:
            scope = self.active(conn, name, lock=True)
            if scope["snapshot_id"] and scope["entities"] != entities:
                raise ValueError("Entities are fixed once data is active")
            conn.execute(update(scopes).where(scopes.c.id == name).values(entities=entities))
