from contextlib import asynccontextmanager
from calendar import monthrange
from datetime import UTC, datetime, date
from decimal import Decimal
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, text, update
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .config import make_store
from .db import evidence, get, identifier, investigations, jobs, reviews, snapshots, uploads, variances
from .jobs import enqueue, run_key
from .storage import PrivateStorage


class Activation(BaseModel):
    expected_snapshot: str | None = None
    acknowledgments: list[str] = Field(default_factory=list)


class InvestigationRequest(BaseModel):
    cutoff: date | None = None
    mode: Literal["as_of", "retrospective"] = "retrospective"
    retry: bool = False


class ReviewRequest(BaseModel):
    decision: Literal["approve", "reject", "close_unresolved"]
    idempotency_key: str = Field(min_length=1, max_length=120)
    reason: str = Field(default="", max_length=2000)


SCOPE = "demo"


def fail(status, code):
    raise HTTPException(status, detail={"code": code})


def scoped(conn, table, key):
    record = get(conn, table, key)
    if not record or record["scope"] != SCOPE:
        fail(404, "not_found")
    return record


def upload_preview(conn, store, record):
    preview = record["preview"] or {}
    scope = store.active(conn)
    status = record["status"]
    manifest = get(conn, snapshots, scope["snapshot_id"])["manifest"] if scope["snapshot_id"] else {}
    if record["id"] == manifest.get("plan") or record["id"] in manifest.get("actuals", {}).values():
        status = "active"
    return dict(id=record["id"], kind=record["kind"], filename=record["filename"], currency=record["currency"],
                status=status, row_count=len(preview.get("rows", [])), issue_count=len(preview.get("issues", [])),
                total=preview.get("total"), period=preview.get("period"), active_snapshot=scope["snapshot_id"])


def variance_view(conn, record, detail=False):
    data = dict(record["data"])
    event = get(conn, reviews, record["approval_id"]) if record["approval_id"] else None
    if event:
        data["review_state"] = event["data"]["state"]
    elif conn.scalar(select(reviews.c.id).where(reviews.c.variance_id == record["id"]).limit(1)):
        data["review_state"] = "rejected"
    else:
        data["review_state"] = "pending"
    if not detail:
        for field in ("plan_source", "actual_sources", "products"):
            data.pop(field)
        return data
    data["active"] = record["snapshot_id"] == get_scope_snapshot(conn)
    history = conn.execute(select(reviews).where(reviews.c.variance_id == record["id"],
                                                  reviews.c.scope == SCOPE)).mappings()
    data["review_history"] = sorted((row["data"] for row in history), key=lambda row: row["timestamp"])
    cases = conn.execute(select(investigations).where(investigations.c.variance_id == record["id"],
                                                      investigations.c.scope == SCOPE)).mappings()
    data["investigations"] = [dict(id=row["id"], job_id=row["job_id"], cutoff=row["cutoff"]) for row in cases]
    return data


def get_scope_snapshot(conn):
    from .db import scopes
    return get(conn, scopes, SCOPE)["snapshot_id"]


def create_app(url=None, files=None, initialize=False):
    store = make_store(url, files)
    if initialize:
        store.initialize()
        store.ensure_scope()

    @asynccontextmanager
    async def lifespan(_):
        if not initialize:
            if store.engine.dialect.name == "sqlite":
                store.initialize()
            store.ensure_scope()
        yield

    app = FastAPI(title="Revenue Variance Workbench", lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver", "api"])
    app.state.store = store
    storage = PrivateStorage(store.files)
    prefix = "/api/v1"

    @app.get("/health/live")
    def live():
        return {"status": "ok"}

    @app.get("/health/ready")
    def ready():
        with store.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ok"}

    @app.post(prefix + "/uploads", status_code=202)
    def upload(file: UploadFile = File(), kind: Literal["plan", "actual"] = Form(),
               currency: str = Form(pattern=r"^[A-Z]{3}$"), scope: Literal["demo"] = Form("demo")):
        if not file.filename or not file.filename.lower().endswith(".xlsx"):
            fail(422, "xlsx_required")
        try:
            digest = storage.put(file.file)
        except ValueError:
            fail(413, "file_too_large")
        with store.transaction() as conn:
            store.active(conn, lock=True)
            record = conn.execute(select(uploads).where(uploads.c.scope == scope, uploads.c.kind == kind,
                                                         uploads.c.digest == digest, uploads.c.currency == currency)
                                  ).mappings().first()
            key = record["id"] if record else identifier()
            if not record:
                conn.execute(uploads.insert().values(id=key, scope=scope, kind=kind, digest=digest,
                                                     currency=currency, status="queued", filename=file.filename[:255]))
            job = enqueue(conn, scope, "preview", run_key("preview", key), {"upload_id": key})
        return {"id": key, "job_id": job}

    @app.get(prefix + "/uploads")
    def list_uploads():
        with store.engine.connect() as conn:
            return [upload_preview(conn, store, row) for row in conn.execute(
                select(uploads).where(uploads.c.scope == SCOPE)).mappings()]

    @app.get(prefix + "/uploads/{key}")
    def preview(key: str):
        with store.engine.connect() as conn:
            return upload_preview(conn, store, scoped(conn, uploads, key))

    @app.get(prefix + "/uploads/{key}/issues")
    def import_issues(key: str, offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=200)):
        with store.engine.connect() as conn:
            issues = (scoped(conn, uploads, key)["preview"] or {}).get("issues", [])
            return {"items": issues[offset:offset + limit], "total": len(issues)}

    @app.get(prefix + "/uploads/{key}/workbook")
    def source_workbook(key: str):
        with store.engine.connect() as conn:
            record = scoped(conn, uploads, key)
            try:
                path = storage.verified(record["digest"])
            except (ValueError, OSError):
                fail(409, "source_integrity_error")
            return FileResponse(path, filename=record["filename"],
                                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    @app.post(prefix + "/uploads/{key}/activate", status_code=202)
    def activate(key: str, request: Activation):
        with store.transaction() as conn:
            scope = store.active(conn, lock=True)
            record = scoped(conn, uploads, key)
            if scope["snapshot_id"] != request.expected_snapshot:
                fail(409, "stale_snapshot")
            if record["status"] != "ready":
                fail(409, "upload_not_ready")
            if scope["currency"] not in (None, record["currency"]):
                fail(409, "currency_mismatch")
            required = {issue["code"] for issue in record["preview"]["issues"] if issue.get("requires_ack")}
            if not required <= set(request.acknowledgments):
                fail(422, "acknowledgments_required")
            if scope["snapshot_id"]:
                manifest = get(conn, snapshots, scope["snapshot_id"])["manifest"]
                if key == manifest["plan"] or key in manifest["actuals"].values():
                    return {"snapshot_id": scope["snapshot_id"]}
            job = enqueue(conn, SCOPE, "activate", run_key("activate", key, request.expected_snapshot),
                          {"upload_id": key, "expected_snapshot": request.expected_snapshot})
        return {"job_id": job}

    @app.get(prefix + "/snapshots")
    def snapshot_history():
        with store.engine.connect() as conn:
            active_snapshot = get_scope_snapshot(conn)
            items = [dict(id=row["id"], active=row["id"] == active_snapshot, manifest=row["manifest"])
                     for row in conn.execute(select(snapshots).where(snapshots.c.scope == SCOPE)).mappings()]
            return {"active_snapshot": active_snapshot, "items": items}

    @app.get(prefix + "/variances")
    def list_variances(month: str | None = None, customer: str | None = None, direction: str | None = None,
                       material: bool | None = None, review_state: str | None = None, cursor: str | None = None,
                       snapshot: str | None = None, limit: int = Query(100, ge=1, le=200)):
        with store.engine.connect() as conn:
            snapshot = snapshot or get_scope_snapshot(conn)
            if not snapshot:
                return {"snapshot_id": None, "items": [], "next_cursor": None, "totals": None}
            scoped(conn, snapshots, snapshot)
            query = select(variances).where(variances.c.scope == SCOPE, variances.c.snapshot_id == snapshot)
            if month:
                query = query.where(variances.c.period == month.replace("-", ""))
            if direction:
                query = query.where(variances.c.direction == direction)
            if material is not None:
                query = query.where(variances.c.material == material)
            records = [variance_view(conn, row) for row in conn.execute(query).mappings()]
        if customer:
            match = customer.casefold()
            records = [row for row in records if match in row["name"].casefold() or match in row["customer_id"]]
        if review_state:
            records = [row for row in records if row["review_state"] == review_state]
        records.sort(key=lambda row: (-abs(Decimal(row["variance"])) if row["variance"] else Decimal(0), row["id"]))
        comparable = [row for row in records if row["coverage"] == "complete"]
        totals = None
        if comparable:
            sums = {field: sum(Decimal(row[field]) for row in comparable) for field in ("plan", "actual", "variance")}
            percentage = (100 * sums["variance"] / sums["plan"]).quantize(Decimal(".0001")) if sums["plan"] > 0 else None
            totals = {field: str(value) for field, value in sums.items()}
            totals.update(percentage=str(percentage) if percentage is not None else None, comparable=len(comparable),
                          currency=comparable[0]["currency"])
        if cursor:
            position = next((i for i, row in enumerate(records) if row["id"] == cursor), None)
            if position is None:
                fail(409, "stale_cursor")
            records = records[position + 1:]
        return {"snapshot_id": snapshot, "items": records[:limit], "totals": totals,
                "next_cursor": records[limit - 1]["id"] if len(records) > limit else None}

    @app.get(prefix + "/variances/{key}")
    def variance(key: str):
        with store.engine.connect() as conn:
            return variance_view(conn, scoped(conn, variances, key), detail=True)

    @app.post(prefix + "/variances/{key}/investigations", status_code=202)
    def investigate(key: str, request: InvestigationRequest):
        with store.transaction() as conn:
            active = store.active(conn, lock=True)
            row = scoped(conn, variances, key)
            if row["snapshot_id"] != active["snapshot_id"] or not row["material"]:
                fail(409, "investigation_requires_active_material_variance")
            year, month = int(row["period"][:4]), int(row["period"][4:])
            cutoff = str(request.cutoff or date(year, month, monthrange(year, month)[1]))
            previous = conn.execute(select(investigations).where(investigations.c.variance_id == key,
                                                                 investigations.c.cutoff == cutoff,
                                                                 investigations.c.mode == request.mode).order_by(investigations.c.generation)).mappings().all()
            if previous and not request.retry:
                case = previous[-1]
                return {"id": case["id"], "job_id": case["job_id"]}
            if previous and any(get(conn, jobs, case["job_id"])["status"] in ("queued", "running") for case in previous):
                fail(409, "investigation_in_progress")
            draft_id = identifier()
            job_id = enqueue(conn, SCOPE, "investigate", run_key("investigate", key, cutoff, request.mode, len(previous)),
                             {"investigation_id": draft_id})
            conn.execute(investigations.insert().values(id=draft_id, scope=SCOPE, variance_id=key,
                                                        job_id=job_id, cutoff=cutoff, mode=request.mode, generation=len(previous)))
        return {"id": draft_id, "job_id": job_id}

    @app.get(prefix + "/jobs/{key}")
    def job(key: str):
        with store.engine.connect() as conn:
            row = scoped(conn, jobs, key)
            return {field: row[field] for field in ("id", "kind", "status", "attempt", "result")}

    @app.get(prefix + "/investigations/{key}")
    def investigation(key: str):
        with store.engine.connect() as conn:
            row = scoped(conn, investigations, key)
            return {"id": key, "variance_id": row["variance_id"], "result": row["result"],
                    "job_id": row["job_id"], "cutoff": row["cutoff"], "mode": row["mode"]}

    @app.get(prefix + "/evidence/{key}")
    def source(key: str):
        with store.engine.connect() as conn:
            row = scoped(conn, evidence, key)
            document = dict(row["data"])
            try:
                storage.verified(document.pop("digest"))
            except (ValueError, OSError):
                fail(409, "source_integrity_error")
            document.pop("attachments", None)
            return document

    @app.get(prefix + "/evidence/{key}/pdf")
    def source_pdf(key: str):
        with store.engine.connect() as conn:
            document = scoped(conn, evidence, key)["data"]
            if document["kind"] != "pdf":
                fail(404, "not_found")
            try:
                path = storage.verified(document["digest"])
            except (ValueError, OSError):
                fail(409, "source_integrity_error")
            return FileResponse(path, media_type="application/pdf")

    @app.post(prefix + "/explanations/{key}/reviews")
    def review(key: str, request: ReviewRequest):
        with store.transaction() as conn:
            scope = store.active(conn, lock=True)
            case = scoped(conn, investigations, key)
            prior = conn.execute(select(reviews).where(reviews.c.scope == SCOPE,
                                                        reviews.c.request_key == request.idempotency_key)).mappings().first()
            if prior:
                if prior["draft_id"] != key or any(prior["data"][field] != getattr(request, field)
                                                   for field in ("decision", "reason")):
                    fail(409, "idempotency_conflict")
                return prior["data"]
            row = scoped(conn, variances, case["variance_id"])
            if row["snapshot_id"] != scope["snapshot_id"] or row["approval_id"] or not case["result"]:
                fail(409, "stale_review")
            if request.decision == "reject" and not request.reason.strip():
                fail(422, "rejection_reason_required")
            insufficient = case["result"]["outcome"] == "insufficient"
            if ((request.decision == "approve" and insufficient)
                    or (request.decision == "close_unresolved" and not insufficient)):
                fail(422, "invalid_review_decision")
            newer = conn.scalar(select(investigations.c.id).where(
                investigations.c.variance_id == row["id"], investigations.c.cutoff == case["cutoff"],
                investigations.c.mode == case["mode"], investigations.c.generation > case["generation"],
            ).limit(1))
            if newer:
                fail(409, "stale_draft")
            already_reviewed = conn.scalar(select(reviews.c.id).where(reviews.c.draft_id == key))
            if already_reviewed:
                fail(409, "draft_already_reviewed")
            event_id = identifier()
            state = {"approve": "approved", "reject": "rejected", "close_unresolved": "unresolved"}[request.decision]
            data = dict(id=event_id, decision=request.decision, reason=request.reason, state=state,
                        reviewer="demo-analyst", timestamp=datetime.now(UTC).isoformat(), draft_id=key)
            conn.execute(reviews.insert().values(id=event_id, scope=SCOPE, draft_id=key, variance_id=row["id"],
                                                 request_key=request.idempotency_key, data=data))
            if request.decision != "reject":
                conn.execute(update(variances).where(variances.c.id == row["id"]).values(approval_id=event_id))
            return data

    return app


app = create_app()
