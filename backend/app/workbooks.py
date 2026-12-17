from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation
import re
from zipfile import ZipFile

from openpyxl import load_workbook

ACTUAL_HEADERS = ("Year", "Month", "FYPeriod", "OSGGoldenID", "Revenue Date", "Entity",
                  "AccountOwner", "Account Name", "Revenue", "Product Name", "RDW Customer ID",
                  "RevenueType", "Sub RevenueType", "Vertical", "SubVertical")


def amount(value):
    try:
        number = Decimal(str(value))
        if number.is_finite() and abs(number) < Decimal("1e16"):
            return str(number.quantize(Decimal(".00000001")))
    except InvalidOperation:
        pass
    raise ValueError("Invalid revenue amount")


def customer_id(value):
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    identifier = str(value)
    if not re.fullmatch(r"[0-9]{1,32}", identifier):
        raise ValueError("Invalid Golden ID")
    return identifier


def parse(path, kind):
    with ZipFile(path) as archive:
        entries = archive.infolist()
        if (len(entries) > 500 or sum(item.file_size for item in entries) > 100 * 1024**2
                or any("vbaProject" in item.filename for item in entries)):
            raise ValueError("Workbook exceeds import limits or contains macros")
    workbook = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    try:
        if kind == "plan":
            return _plan(workbook["Sheet1"])
        return _actual(workbook["Export"])
    finally:
        workbook.close()


def _plan(sheet):
    header = next(sheet.iter_rows(min_row=6, max_row=6, min_col=4, max_col=17, values_only=True))
    if header[:2] != ("Golden ID", "Customer") or not all(isinstance(day, date) for day in header[2:]):
        raise ValueError("Invalid AOP headers")
    periods = [day.strftime("%Y%m") for day in header[2:]]
    if [period[4:] for period in periods] != [f"{month:02}" for month in range(1, 13)]             or len({period[:4] for period in periods}) != 1:
        raise ValueError("AOP must contain January through December of one year")
    rows, seen = [], set()
    for index, (raw_id, name, *values) in enumerate(
        sheet.iter_rows(min_row=7, min_col=4, max_col=17, values_only=True), 7
    ):
        if index > 100000:
            raise ValueError("Workbook has too many rows")
        if all(value is None for value in [raw_id, name, *values]):
            continue
        identifier = customer_id(raw_id)
        if identifier in seen or not name:
            raise ValueError(f"Missing name or duplicate plan ID at row {index}")
        seen.add(identifier)
        for col, (period, value) in enumerate(zip(periods, values), ord("F")):
            rows.append(dict(customer_id=identifier, name=str(name), period=period,
                             amount=amount(value), locator=f"Sheet1!{chr(col)}{index}"))
    if not rows:
        raise ValueError("Empty AOP")
    return dict(rows=rows, period=None, issues=[])


def _actual(sheet):
    iterator = sheet.iter_rows(max_col=len(ACTUAL_HEADERS), values_only=True)
    if next(iterator, ()) != ACTUAL_HEADERS:
        raise ValueError("Invalid Export headers")
    issues, rows, periods, fingerprints = [], [], set(), Counter()
    for index, values in enumerate(iterator, 2):
        if index > 100000:
            raise ValueError("Workbook has too many rows")
        if all(value is None for value in values):
            continue
        year, month, fiscal, raw_id, revenue_date, entity, _, name, revenue, product, *_ = values
        if not all(isinstance(value, int) for value in (year, month, fiscal)) or not 1 <= month <= 12:
            raise ValueError(f"Invalid fiscal fields at Export row {index}")
        period = f"{year:04}{month:02}"
        if str(fiscal) != period or not isinstance(revenue_date, date) or not all((entity, name, product)):
            raise ValueError(f"Invalid required fields at Export row {index}")
        periods.add(period)
        locator = f"Export!I{index}"
        if revenue_date.strftime("%Y%m") != period:
            issues.append(dict(code="date_mismatch", locator=locator, requires_ack=True,
                               detail=f"Revenue Date {revenue_date:%Y-%m-%d} differs from fiscal period {period}"))
        dimensions = {key: str(value) if value is not None else None
                      for key, value in zip(ACTUAL_HEADERS[5:], values[5:]) if key != "Revenue"}
        row = dict(customer_id=customer_id(raw_id), name=str(name), period=period,
                   amount=amount(revenue), locator=locator, revenue_date=revenue_date.strftime("%Y-%m-%d"),
                   dimensions=dimensions)
        fingerprint = (row["customer_id"], row["amount"], *dimensions.values())
        fingerprints[fingerprint] += 1
        if fingerprints[fingerprint] > 1:
            issues.append(dict(code="duplicate_actual", locator=locator, requires_ack=False,
                               detail="An apparent duplicate was retained"))
        rows.append(row)
    if len(periods) != 1:
        raise ValueError("Actuals must contain exactly one fiscal period")
    return dict(rows=rows, period=periods.pop(), issues=issues)
