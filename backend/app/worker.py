import argparse
from collections import Counter
from decimal import Decimal
import logging
from time import sleep, time
from zipfile import BadZipFile

from openai import APIConnectionError, APIStatusError
from sqlalchemy import delete, func, select, update

from .db import get, identifier, investigations, scopes, snapshots, uploads, variances, workers
from .evidence import retrieve
from .investigations import generate
from .jobs import claim, finish
from .reconciliation import reconcile
from .storage import PrivateStorage
from .workbooks import parse

log = logging.getLogger(__name__)


def preview_upload(store, job):
    upload_id = job["payload"]["upload_id"]
    with store.engine.connect() as conn:
        upload = get(conn, uploads, upload_id)
    try:
        path = PrivateStorage(store.files).verified(upload["digest"])
        with path.open("rb") as source:
            preview = parse(source, upload["kind"])
    except (ValueError, KeyError, BadZipFile, OSError) as exc:
        def reject(conn):
            conn.execute(update(uploads).where(uploads.c.id == upload_id)
                         .values(status="rejected", preview={"issues": [{"code": "invalid_workbook", "detail": str(exc)}]}))
            return {"upload_id": upload_id}
        finish(store, job, reject, error="invalid_workbook")
        return
    preview["total"] = str(sum(Decimal(row["amount"]) for row in preview["rows"]))
    preview["parser_version"] = 1

    def publish(conn):
        scope = store.active(conn, upload["scope"], lock=True)
        current = get(conn, snapshots, scope["snapshot_id"]) if scope["snapshot_id"] else None
        if upload["kind"] == "actual" and current:
            manifest = current["manifest"]
            if manifest["plan"]:
                plan = get(conn, uploads, manifest["plan"])["preview"]
                known = {row["customer_id"] for row in plan["rows"]}
                for row in preview["rows"]:
                    if row["customer_id"] not in known:
                        preview["issues"].append(dict(code="unexpected_id", locator=row["locator"],
                                                      detail="Customer is absent from the active AOP", requires_ack=False))
            for period, batch_id in manifest["actuals"].items():
                if period != preview["period"] and signature(get(conn, uploads, batch_id)["preview"]) == signature(preview):
                    preview["issues"].append(dict(code="repeat_month", detail=f"Business rows match {period}",
                                                  requires_ack=False))
        conn.execute(update(uploads).where(uploads.c.id == upload_id).values(status="ready", preview=preview))
        return {"upload_id": upload_id}
    finish(store, job, publish)


def signature(preview):
    return Counter((row["customer_id"], row["amount"], tuple(sorted(row["dimensions"].items())))
                   for row in preview["rows"])


def activate(store, job):
    payload = job["payload"]
    with store.engine.connect() as conn:
        upload = get(conn, uploads, payload["upload_id"])
        previous = get(conn, snapshots, payload["expected_snapshot"]) if payload["expected_snapshot"] else None
        scope = store.active(conn, job["scope"])
        manifest = previous["manifest"] if previous else {"plan": None, "actuals": {}}
        if upload["kind"] == "plan":
            manifest["plan"] = upload["id"]
        else:
            manifest["actuals"][upload["preview"]["period"]] = upload["id"]
        manifest["rules_version"] = 1
        manifest["entities"] = scope["entities"]
        manifest["currency"] = upload["currency"]
        plan = get(conn, uploads, manifest["plan"])["preview"] if manifest["plan"] else None
        actuals = [get(conn, uploads, key)["preview"] for key in manifest["actuals"].values()]
        rows = reconcile(plan, actuals, scope["entities"])

    def publish(conn):
        current = store.active(conn, job["scope"], lock=True)
        if (current["snapshot_id"] != payload["expected_snapshot"] or current["entities"] != manifest["entities"]
                or current["currency"] not in (None, upload["currency"])):
            return {"conflict": "stale_snapshot"}
        snapshot_id = identifier()
        conn.execute(snapshots.insert().values(id=snapshot_id, scope=job["scope"], manifest=manifest))
        records = []
        for row in rows:
            key = identifier()
            gap = Decimal(row["variance"]) if row["variance"] is not None else None
            row.update(id=key, snapshot_id=snapshot_id, currency=upload["currency"])
            if row["plan_source"]:
                row["plan_source"] = dict(row["plan_source"], upload_id=manifest["plan"])
            row["actual_sources"] = [dict(source, upload_id=manifest["actuals"][row["period"]])
                                     for source in row["actual_sources"]]
            records.append(dict(id=key, scope=job["scope"], snapshot_id=snapshot_id, period=row["period"],
                                customer_id=row["customer_id"], direction=row["direction"], material=row["material"],
                                gap=gap, magnitude=abs(gap) if gap is not None else None, data=row))
        if records:
            conn.execute(variances.insert(), records)
        conn.execute(update(scopes).where(scopes.c.id == job["scope"])
                     .values(snapshot_id=snapshot_id, currency=upload["currency"]))
        return {"snapshot_id": snapshot_id}
    finish(store, job, publish)


def investigate(store, job):
    investigation_id = job["payload"]["investigation_id"]
    with store.engine.connect() as conn:
        case = get(conn, investigations, investigation_id)
        variance = get(conn, variances, case["variance_id"])["data"]
        packet = retrieve(conn, job["scope"], variance, case["cutoff"], case["mode"])
    result = generate(packet, variance, case["cutoff"], case["mode"])

    def publish(conn):
        conn.execute(update(investigations).where(investigations.c.id == investigation_id).values(result=result))
        return {"investigation_id": investigation_id}
    finish(store, job, publish)


def run_once(store):
    job = claim(store)
    if not job:
        return False
    try:
        {"preview": preview_upload, "activate": activate, "investigate": investigate}[job["kind"]](store, job)
    except APIConnectionError:
        finish(store, job, error="provider_connection", retryable=True)
    except APIStatusError as exc:
        finish(store, job, error=f"provider_http_{exc.status_code}", retryable=exc.status_code == 429 or exc.status_code >= 500)
    except RuntimeError as exc:
        allowed = {"openai_key_missing", "provider_incomplete", "provider_refusal", "invalid_outcome",
                   "invalid_citation", "unsupported_attribution"}
        finish(store, job, error=str(exc) if str(exc) in allowed else "job_failed")
    except Exception:
        log.error("job_failed id=%s kind=%s", job["id"], job["kind"])
        finish(store, job, error="job_failed")
    return True


def heartbeat(store, worker_id, now=None):
    timestamp = int(time()) if now is None else now
    with store.transaction() as conn:
        if get(conn, workers, worker_id):
            conn.execute(update(workers).where(workers.c.id == worker_id).values(seen_at=timestamp))
        else:
            conn.execute(workers.insert().values(id=worker_id, seen_at=timestamp))
        conn.execute(delete(workers).where(workers.c.seen_at < timestamp - 3600))


def is_worker_ready(store, now=None):
    timestamp = int(time()) if now is None else now
    with store.engine.connect() as conn:
        last_seen = conn.scalar(select(func.max(workers.c.seen_at)))
    return last_seen is not None and timestamp - last_seen <= 210


def main():
    from .config import make_store

    parser = argparse.ArgumentParser()
    parser.add_argument("--healthcheck", action="store_true")
    args = parser.parse_args()
    store = make_store()
    if args.healthcheck:
        raise SystemExit(0 if is_worker_ready(store) else 1)
    worker_id = identifier()
    last_report = 0
    while True:
        now = int(time())
        if now - last_report >= 10:
            heartbeat(store, worker_id, now)
            last_report = now
        if not run_once(store):
            sleep(1)


if __name__ == "__main__":
    main()
