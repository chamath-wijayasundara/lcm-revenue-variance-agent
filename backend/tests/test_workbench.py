from decimal import Decimal
from pathlib import Path

from app.workbooks import parse
from app.reconciliation import reconcile

FIXTURES = Path(__file__).resolve().parents[2] / "docs/Synthetic Data"


def test_fixture_reconciliation():
    plan = parse(FIXTURES / "AOP 2026.xlsx", "plan")
    actuals = [parse(path, "actual") for path in (FIXTURES / "Actual Revenue").glob("*.xlsx")]
    assert len(plan["rows"]) == 180
    assert all(len(batch["rows"]) == 51 for batch in actuals)
    feb = next(batch for batch in actuals if batch["period"] == "202602")
    assert "date_mismatch" in {issue["code"] for issue in feb["issues"]}
    rows = reconcile(plan, actuals)
    assert sum(row["coverage"] == "complete" for row in rows) == 75
    assert sum(row["coverage"] == "unloaded_month" for row in rows) == 105
    expected = ["-419810.18", "-503861.27", "-876728.23", "-674712.75", "-855730.68"]
    for month, amount in enumerate(expected, 1):
        total = sum(Decimal(row["variance"]) for row in rows
                    if row["period"] == f"2026{month:02d}")
        assert total.quantize(Decimal(".01")) == Decimal(amount)
    metro = next(row for row in rows if row["period"] == "202604" and "Metro Agro" in row["name"])
    assert Decimal(metro["variance"]).quantize(Decimal(".01")) == Decimal("-73229.04")
    velocity = next(row for row in rows if row["period"] == "202604" and "Velocity" in row["name"])
    assert velocity["percentage"] is None and velocity["material"]
