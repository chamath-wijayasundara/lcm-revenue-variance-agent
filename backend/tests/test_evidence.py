from datetime import date

import pytest

from app.db import Store
from app.evidence import index_sources, retrieve
from app.investigations import Draft, Driver, generate
from test_workbench import FIXTURES


def test_retrieval_is_customer_and_cutoff_scoped(tmp_path):
    store = Store(f"sqlite:///{tmp_path / 'test.db'}", tmp_path / "files")
    store.initialize()
    summary = index_sources(store, FIXTURES)
    assert summary == {"emails": 46, "threads": 32, "pdf_pages": 7}
    variance = {"name": "Metro Agro LLC", "period": "202604", "products": {}}
    with store.engine.connect() as conn:
        packet = retrieve(conn, "demo", variance, "2026-04-30", "retrospective")
        earlier = retrieve(conn, "demo", variance, "2026-04-21", "as_of")
        other_scope = retrieve(conn, "other", variance, "2026-04-30", "retrospective")
        bridge = retrieve(conn, "demo", dict(variance, name="Bridge Packaging Ltd."), "2026-05-31", "retrospective")
    assert any("Revenue likely shifting" in item["title"] and "Metro Agro" in item["text"] for item in packet)
    assert all("Bright Foods" not in item["title"] and "Pioneer" not in item["title"] for item in packet)
    assert any(item["kind"] == "pdf" for item in packet)
    assert earlier == other_scope == []
    assert any("signature fields are blank" in item.get("status", "") for item in bridge)


def test_model_rejects_unknown_citation(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic")
    draft = Draft(outcome="partial", summary="Timing may contribute.",
                  drivers=[Driver(category="timing", claim="Campaigns moved.", evidence_ids=["unknown"])],
                  limitations=[], conflicts=[])
    response = SimpleNamespace(status="completed", output_parsed=draft)
    monkeypatch.setattr("app.investigations.OpenAI", lambda **_: SimpleNamespace(
        responses=SimpleNamespace(parse=lambda **_: response)))
    context = dict(period="202604", name="Metro Agro", plan="100", actual="50", variance="-50",
                   coverage="complete", products={}, currency="USD")
    with pytest.raises(RuntimeError, match="invalid_citation"):
        generate([{"id": "valid", "text": "Campaigns moved."}], context, str(date(2026, 4, 30)), "as_of")
