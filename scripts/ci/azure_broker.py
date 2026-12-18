"""IM-103 #9. Read dispatch queue counters without waking a consumer or touching any message."""
from datetime import datetime, timedelta, timezone
import re
from urllib.parse import quote, urlencode

import azure_test as host
from azure_test import require

METRICS = ("IncomingMessages", "OutgoingMessages", "CompleteMessage", "AbandonMessage")
QUEUE = host.QUEUES[0]
MINUTES = 10


def timestamp(value):
    require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:00(?:\.0+)?Z", value),
            "Expected a UTC minute.")
    return datetime.fromisoformat(value[:-1] + "+00:00")


def observations(reply, bus, start, end):
    """Keep missing minutes unknown. Only named, queue-specific counts are observations."""
    require(reply["interval"] == "PT1M" and not reply.get("nextLink")
            and list(map(timestamp, reply["timespan"].split("/"))) == [start, end],
            "Unexpected metrics window or granularity.")
    result = {}
    for row in reply["value"]:
        name = row["name"]["value"]
        require(name in METRICS and name not in result and row["unit"] == "Count"
                and row.get("errorCode", "Success") == "Success" and not row.get("errorMessage")
                and row["id"].lower() == (bus + "/providers/Microsoft.Insights/metrics/" + name).lower(),
                "Missing, duplicate or unexpected TEST metric.")
        values = {}
        result[name] = values
        if not row["timeseries"]:
            continue
        series, = row["timeseries"]
        dimension, = series["metadatavalues"]
        require(dimension["name"]["value"].lower() == "entityname" and dimension["value"].lower() == QUEUE,
                "Cannot identify the dispatch queue in Azure Monitor.")
        seen = set()
        for point in series["data"]:
            when = timestamp(point["timeStamp"])
            require(start <= when < end and when not in seen, "Overlapping or out-of-window TEST samples.")
            seen.add(when)
            total = point.get("total")
            if total is not None:
                require(type(total) in (int, float) and 0 <= total < 2**53 and int(total) == total,
                        "Invalid TEST queue count.")
                values[when] = int(total)
    require(result.keys() == set(METRICS), "Incomplete TEST metrics response.")
    return result


def inspect(window):
    require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}Z", window),
            "Use YYYY-MM-DDTHH:MMZ for the broker inspection start.")
    start = timestamp(window[:-1] + ":00Z")
    end = start + timedelta(minutes=MINUTES)
    require(end <= datetime.now(timezone.utc), "Wait for ten complete UTC minutes.")
    scope = host.checked_scope()
    bus = scope + host.BUS
    host.verify(bus, host.BUS)
    host.check_hosting(scope)
    span = f"{start:%Y-%m-%dT%H:%M:%SZ}/{end:%Y-%m-%dT%H:%M:%SZ}"
    query = urlencode({"api-version": "2023-10-01", "metricnames": ",".join(METRICS),
                       "timespan": span, "interval": "PT1M", "aggregation": "Total",
                       "$filter": f"EntityName eq '{QUEUE}'", "ValidateDimensions": "true"}, quote_via=quote)
    url = f"https://management.azure.com{bus}/providers/Microsoft.Insights/metrics?{query}"
    reply = host.az("rest", "--method", "get", "--url", url)
    counts = observations(reply, bus, start, end)
    print(f"TEST {QUEUE} per minute UTC — {span}. A dash means unknown.")
    print("    UTC    " + "  ".join(METRICS))
    for index in range(MINUTES):
        minute = start + timedelta(minutes=index)
        print(f"    {minute:%H:%M}  " + "  ".join(str(counts[k].get(minute, "-")).rjust(len(k)) for k in METRICS))
    print("Aggregate observations only. Correlate with the isolated run, callback and phone receipt. Never replay.")
