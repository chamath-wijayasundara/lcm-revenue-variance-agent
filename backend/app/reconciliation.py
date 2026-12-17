from collections import defaultdict
from decimal import Decimal


def reconcile(plan, actuals, entities=None):
    planned = {(row["period"], row["customer_id"]): row for row in plan["rows"]} if plan else {}
    booked = defaultdict(list)
    loaded = {batch["period"] for batch in actuals}
    for batch in actuals:
        for row in batch["rows"]:
            if entities is None or row["dimensions"]["Entity"] in entities:
                booked[row["period"], row["customer_id"]].append(row)
    result = []
    for period, identifier in sorted(planned.keys() | booked.keys()):
        baseline = planned.get((period, identifier))
        lines = booked.get((period, identifier), [])
        target = Decimal(baseline["amount"]) if baseline else None
        actual = sum((Decimal(line["amount"]) for line in lines), Decimal(0)) if lines else None
        variance = actual - target if actual is not None and target is not None else None
        percentage = 100 * variance / target if variance is not None and target > 0 else None
        direction = None if variance is None else "under" if variance < 0 else "over" if variance > 0 else "on_plan"
        coverage = "complete"
        if baseline is None:
            coverage = "missing_plan"
        elif period not in loaded:
            coverage = "unloaded_month"
        elif not lines:
            coverage = "missing_actual"
        material = variance is not None and (
            abs(variance) >= 10000 or (abs(variance) >= 1000 and percentage is not None and abs(percentage) >= 10)
        )
        products = defaultdict(Decimal)
        for line in lines:
            products[line["dimensions"]["Product Name"]] += Decimal(line["amount"])
        result.append(dict(period=period, customer_id=identifier, name=(baseline or lines[0])["name"],
                           plan=str(target) if target is not None else None,
                           actual=str(actual) if actual is not None else None,
                           variance=str(variance) if variance is not None else None,
                           percentage=str(percentage.quantize(Decimal(".0001"))) if percentage is not None else None,
                           baseline_flag="nonpositive_plan" if target is not None and target <= 0 else None,
                           direction=direction, coverage=coverage, material=material,
                           plan_source=baseline, actual_sources=lines,
                           products={key: str(value) for key, value in products.items()}))
    return result
