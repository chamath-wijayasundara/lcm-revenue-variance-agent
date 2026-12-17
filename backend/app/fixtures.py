import argparse
from pathlib import Path

from fastapi.testclient import TestClient

from .evidence import index_sources
from .main import create_app
from .worker import run_once


def main():
    parser = argparse.ArgumentParser(description="Load supplied synthetic evidence and financial workbooks")
    parser.add_argument("root", type=Path)
    parser.add_argument("--currency", default="USD")
    parser.add_argument("--entity", action="append", help="Approved actuals entity (repeat to include several)")
    parser.add_argument("--month", help="Optional actual workbook filename fragment, such as Apr")
    args = parser.parse_args()
    app = create_app()
    store = app.state.store

    def check(response):
        response.raise_for_status()
        return response.json()

    def process(client, job_id):
        while (job := check(client.get(f"/api/v1/jobs/{job_id}")))["status"] == "queued":
            if not run_once(store):
                break
        job = check(client.get(f"/api/v1/jobs/{job_id}"))
        if job["status"] != "done" or job["result"].get("conflict"):
            raise RuntimeError(f"Fixture job {job_id} ended with {job['status']}: {job['result']}")

    with TestClient(app) as client:
        if args.entity:
            store.configure_scope(sorted(set(args.entity)))
        print(index_sources(store, args.root))
        files = [("plan", args.root / "AOP 2026.xlsx")]
        files += [("actual", path) for path in sorted((args.root / "Actual Revenue").glob("*.xlsx"))
                  if not args.month or args.month.casefold() in path.name.casefold()]
        for kind, path in files:
            with path.open("rb") as stream:
                upload = check(client.post("/api/v1/uploads", files={"file": (path.name, stream)},
                                           data={"kind": kind, "currency": args.currency}))
            process(client, upload["job_id"])
            preview = check(client.get(f"/api/v1/uploads/{upload['id']}"))
            if preview["status"] != "active":
                result = check(client.post(f"/api/v1/uploads/{upload['id']}/activate", json={
                    "expected_snapshot": preview["active_snapshot"],
                    "acknowledgments": ["date_mismatch"] if "Fab" in path.name else [],
                }))
                if result.get("job_id"):
                    process(client, result["job_id"])
            print(f"Active: {path.name} ({preview['row_count']} rows, {preview['total']} {args.currency})")


if __name__ == "__main__":
    main()
