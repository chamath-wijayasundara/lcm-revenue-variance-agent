from hashlib import sha256
import json
from time import time

from sqlalchemy import and_, or_, select, update

from .db import identifier, jobs

MAX_ATTEMPTS = 3


def run_key(*parts):
    return sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def enqueue(conn, scope, kind, key, payload):
    existing = conn.scalar(select(jobs.c.id).where(jobs.c.run_key == key))
    if existing:
        return existing
    job_id = identifier()
    conn.execute(jobs.insert().values(id=job_id, scope=scope, kind=kind, run_key=key, payload=payload,
                                      status="queued", scheduled=int(time()), attempt=0))
    return job_id


def claim(store):
    now = int(time())
    with store.transaction() as conn:
        conn.execute(update(jobs).where(jobs.c.status == "running", jobs.c.lease <= now,
                                        jobs.c.attempt >= MAX_ATTEMPTS)
                     .values(status="failed", result={"error": "lease_expired"}))
        query = select(jobs).where(
            or_(and_(jobs.c.status == "queued", jobs.c.scheduled <= now),
                and_(jobs.c.status == "running", jobs.c.lease <= now))
        ).order_by(jobs.c.scheduled, jobs.c.id).limit(1).with_for_update(skip_locked=True)
        job = conn.execute(query).mappings().first()
        if not job:
            return None
        lease = dict(job, token=identifier(), attempt=job["attempt"] + 1)
        conn.execute(update(jobs).where(jobs.c.id == job["id"])
                     .values(status="running", token=lease["token"], attempt=lease["attempt"], lease=now + 180))
        return lease


def finish(store, lease, publish=None, error=None, retryable=False):
    with store.transaction() as conn:
        # Publication and lease fencing use one transaction.
        current = conn.execute(select(jobs).where(jobs.c.id == lease["id"]).with_for_update()).mappings().one()
        if current["token"] != lease["token"] or current["status"] != "running" or current["lease"] <= int(time()):
            return
        result = publish(conn) if publish else {}
        should_retry = retryable and lease["attempt"] < MAX_ATTEMPTS
        status = "queued" if should_retry else "failed" if error else "done"
        if error:
            result = dict(result, error=error)
        conn.execute(update(jobs).where(jobs.c.id == lease["id"])
                     .values(status=status, result=result, scheduled=int(time()) + 2 ** lease["attempt"]))
