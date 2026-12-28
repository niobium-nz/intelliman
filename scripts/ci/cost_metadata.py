"""Bounded private Azure cost read, with an intentionally redacted public status."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import re

API = "2025-03-01"
DAYS = 7


def require(ok):
    if not ok:
        raise ValueError("Cost metadata is unavailable or malformed.")


def period(now):
    require(isinstance(now, datetime) and now.utcoffset() == timedelta(0))
    # Only complete UTC days older than 48 hours; the latest eligible day
    # still represents provisional current-period billing, not a final bill.
    last = (now - timedelta(hours=48)).date() - timedelta(days=1)
    first = last - timedelta(days=DAYS - 1)
    return first, last


def query(scope, stage, now):
    require(stage in ("TEST", "PROD") and isinstance(scope, str) and re.fullmatch(
        r"/subscriptions/[a-fA-F0-9-]{36}/resourceGroups/rg-intelliman-" + stage.lower() + r"/providers/", scope))
    first, last = period(now)
    url = "https://management.azure.com" + scope + "Microsoft.CostManagement/query?api-version=" + API
    body = {"type": "Usage", "timeframe": "Custom",
        "timePeriod": {"from": first.isoformat() + "T00:00:00Z", "to": last.isoformat() + "T23:59:59Z"},
        "dataset": {"granularity": "Daily", "aggregation": {"totalCost": {"name": "PreTaxCost", "function": "Sum"}}}}
    return url, body


def readback(value, now):
    first, last = period(now)
    p = value.get("properties") if isinstance(value, dict) else None
    require(isinstance(p, dict) and isinstance(p.get("columns"), list) and isinstance(p.get("rows"), list))
    # Only one bounded response is admitted. Never follow a continuation or
    # interpret a malformed marker as the end of the observations.
    require("error" not in value and "error" not in p
            and value.get("nextLink") is None and p.get("nextLink") is None)
    fields = [item.get("name") for item in p["columns"]]
    require(len(fields) == len(set(fields)) == 3 and "UsageDate" in fields and "Currency" in fields
            and len(set(fields).intersection({"Cost", "PreTaxCost", "totalCost"})) == 1)
    cost_index = next(fields.index(name) for name in ("Cost", "PreTaxCost", "totalCost") if name in fields)
    date_index, currency_index = fields.index("UsageDate"), fields.index("Currency")
    require(len(p["rows"]) <= 28)
    rows = {}
    for row in p["rows"]:
        require(isinstance(row, list) and len(row) == len(fields))
        day = row[date_index]
        if type(day) is int:
            text = str(day)
            require(re.fullmatch(r"[0-9]{8}", text))
            observed = datetime.strptime(text, "%Y%m%d").date()
        else:
            require(isinstance(day, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", day))
            observed = date.fromisoformat(day)
        currency = row[currency_index]
        require(first <= observed <= last and isinstance(currency, str) and re.fullmatch(r"[A-Z]{3}", currency))
        amount = row[cost_index]
        require(type(amount) in (int, float, Decimal) and not isinstance(amount, bool))
        try:
            number = Decimal(str(amount))
        except InvalidOperation as error:
            raise ValueError("Invalid cost amount.") from error
        require(number.is_finite() and (observed, currency) not in rows)
        rows[observed, currency] = number
    # Private daily values can be consumed by an authenticated dashboard.
    # Never assume a missing day is zero, or sum different currencies.
    return {"start": first, "end": last, "rows": rows}


def summary(private):
    dates = {item[0] for item in private["rows"]}
    expected = {private["start"] + timedelta(days=offset) for offset in range(DAYS)}
    require(dates <= expected)
    return {"costMetadata": "available" if dates == expected else "partial" if dates else "unavailable",
            "requestedDays": DAYS, "reportedDays": len(dates), "fromUtcDay": private["start"].isoformat(),
            "throughUtcDay": private["end"].isoformat(), "latestReportedUtcDay": max(dates).isoformat() if dates else None,
            "billingAmountsPublished": False, "dataFinal": False, "providerCreditsQueried": False}
