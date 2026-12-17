from time import time

from sqlalchemy import update

from app.db import Store, jobs, get
from app.jobs import claim, enqueue, finish


def test_stale_lease_cannot_publish(tmp_path):
    store = Store(f"sqlite:///{tmp_path / 'test.db'}", tmp_path / "files")
    store.initialize()
    with store.transaction() as conn:
        job_id = enqueue(conn, "demo", "preview", "queue-key", {})
        assert enqueue(conn, "demo", "preview", "queue-key", {}) == job_id
    first = claim(store)
    assert claim(store) is None
    with store.transaction() as conn:
        conn.execute(update(jobs).where(jobs.c.id == job_id).values(lease=int(time()) - 1))
    second = claim(store)
    assert first["token"] != second["token"]
    def publish_stale(_):
        raise AssertionError("Stale worker published")
    finish(store, first, publish_stale)
    finish(store, second, lambda _: {"published": True})
    with store.engine.connect() as conn:
        row = get(conn, jobs, job_id)
    assert row["status"] == "done" and row["result"] == {"published": True}


def test_worker_heartbeat_expires(tmp_path):
    from app.worker import heartbeat, is_worker_ready

    store = Store(f"sqlite:///{tmp_path / 'test.db'}", tmp_path / "files")
    store.initialize()
    assert not is_worker_ready(store, now=500)
    heartbeat(store, "worker-test", now=500)
    assert is_worker_ready(store, now=700)
    assert not is_worker_ready(store, now=711)
