from fastapi.testclient import TestClient

from app.main import create_app
from app.worker import run_once
from test_workbench import FIXTURES


def test_upload_activate_and_review(tmp_path):
    app = create_app(f"sqlite:///{tmp_path / 'test.db'}", tmp_path / "files", initialize=True)
    client = TestClient(app)
    store = app.state.store
    for kind, path in [("plan", FIXTURES / "AOP 2026.xlsx"),
                       ("actual", next((FIXTURES / "Actual Revenue").glob("*Apr*")))]:
        with path.open("rb") as stream:
            response = client.post("/api/v1/uploads", data={"kind": kind, "currency": "USD"},
                                   files={"file": (path.name, stream)})
        assert response.status_code == 202, response.text
        upload = response.json()["id"]
        assert run_once(store)
        preview = client.get(f"/api/v1/uploads/{upload}").json()
        assert preview["status"] == "ready"
        activation = client.post(f"/api/v1/uploads/{upload}/activate",
                                 json={"expected_snapshot": preview["active_snapshot"]})
        assert activation.status_code == 202, activation.text
        assert run_once(store)
    rows = client.get("/api/v1/variances", params={"month": "202604", "customer": "Metro"}).json()["items"]
    metro, = rows
    assert metro["variance"].startswith("-73229.")
    response = client.post(f"/api/v1/variances/{metro['id']}/investigations", json={})
    assert response.status_code == 202, response.text
    assert run_once(store)
    draft = client.get(f"/api/v1/investigations/{response.json()['id']}").json()
    assert draft["result"]["outcome"] == "insufficient"
    result = client.post(f"/api/v1/explanations/{draft['id']}/reviews",
                         json={"decision": "close_unresolved", "idempotency_key": "one"})
    assert result.status_code == 200, result.text
    assert client.get(f"/api/v1/variances/{metro['id']}").json()["review_state"] == "unresolved"


def test_cited_approval_survives_reload_and_replacement(tmp_path, monkeypatch):
    import io
    from openpyxl import load_workbook
    from app.evidence import index_sources

    url = f"sqlite:///{tmp_path / 'test.db'}"
    files = tmp_path / "files"
    app = create_app(url, files, initialize=True)
    client = TestClient(app)
    store = app.state.store
    index_sources(store, FIXTURES)

    def activate(kind, filename, stream):
        response = client.post("/api/v1/uploads", data={"kind": kind, "currency": "USD"},
                               files={"file": (filename, stream)})
        assert response.status_code == 202, response.text
        key = response.json()["id"]
        assert run_once(store)
        preview = client.get(f"/api/v1/uploads/{key}").json()
        response = client.post(f"/api/v1/uploads/{key}/activate",
                               json={"expected_snapshot": preview["active_snapshot"]})
        assert response.status_code == 202, response.text
        assert run_once(store)
        assert client.get(f"/api/v1/jobs/{response.json()['job_id']}").json()["status"] == "done"

    actual = next((FIXTURES / "Actual Revenue").glob("*Apr*"))
    with (FIXTURES / "AOP 2026.xlsx").open("rb") as stream:
        activate("plan", "AOP.xlsx", stream)
    with actual.open("rb") as stream:
        activate("actual", actual.name, stream)

    def metro(api_client):
        return api_client.get("/api/v1/variances", params={"month": "202604", "customer": "Metro"}).json()["items"][0]

    def synthetic_model(packet, variance, cutoff, mode):
        citation = next(item for item in packet if "Revenue likely shifting" in item["title"])
        return {"outcome": "partial", "drivers": [{"category": "timing", "claim": "Campaigns were deferred.",
                                                  "evidence_ids": [citation["id"]]}],
                "summary": "Timing likely contributed.", "confidence": "medium",
                "limitations": ["The amount deferred is unverified."], "conflicts": [],
                "cutoff": cutoff, "mode": mode, "news": "No market news supplied"}

    monkeypatch.setattr("app.worker.generate", synthetic_model)
    original = metro(client)
    response = client.post(f"/api/v1/variances/{original['id']}/investigations", json={})
    case = response.json()["id"]
    assert run_once(store)
    response = client.get(f"/api/v1/investigations/{case}").json()
    citation, = response["result"]["drivers"][0]["evidence_ids"]
    assert "Metro Agro" in client.get(f"/api/v1/evidence/{citation}").json()["text"]
    approval = client.post(f"/api/v1/explanations/{case}/reviews",
                           json={"decision": "approve", "idempotency_key": "metro-approval"})
    assert approval.status_code == 200, approval.text
    reloaded = TestClient(create_app(url, files, initialize=True))
    assert reloaded.get(f"/api/v1/variances/{original['id']}").json()["review_state"] == "approved"

    workbook = load_workbook(actual)
    workbook["Export"]["I48"] = 21
    replacement = io.BytesIO()
    workbook.save(replacement)
    replacement.seek(0)
    activate("actual", "replacement.xlsx", replacement)
    assert metro(client)["review_state"] == "pending"
    history = client.get(f"/api/v1/variances/{original['id']}").json()
    assert history["review_state"] == "approved" and not history["active"]
    assert client.get(f"/api/v1/evidence/{citation}").status_code == 200
    stale = client.post(f"/api/v1/explanations/{case}/reviews",
                        json={"decision": "reject", "reason": "new", "idempotency_key": "stale"})
    assert stale.status_code == 409
