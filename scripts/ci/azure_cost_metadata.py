"""Read only the exact owning project group's Azure Cost Management query."""
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import http.client
import json
import os
import sys
from urllib.parse import urlsplit

import azure_test as azure
from azure_onboarding_window import require_scope
from azure_retention_readiness import read_page
from check_lifecycle_receipt import unique
from cost_metadata import period, query, readback, require, summary


def request(url, body, token, connect=http.client.HTTPSConnection):
    parsed = urlsplit(url)
    require(parsed.scheme == "https" and parsed.netloc == "management.azure.com"
            and "/providers/Microsoft.CostManagement/query" in parsed.path and not parsed.fragment)
    require(isinstance(token, str) and bool(token))
    channel = connect("management.azure.com", timeout=35)
    try:
        # Cost Management Query uses POST for a non-mutating data query, not
        # creation of a budget/export, resource change, or spending action.
        channel.request("POST", parsed.path + "?" + parsed.query, json.dumps(body).encode(),
                        {"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        with channel.getresponse() as response:
            if response.status != 200:
                return None
            # A parseable prefix does not establish that the whole query arrived.
            raw = read_page(response, 128 * 1024)
            return json.loads(raw, parse_float=Decimal, object_pairs_hook=unique)
    finally:
        channel.close()


def main():
    stage = os.environ["STAGE"]
    require(os.environ["GITHUB_REPOSITORY"] == "niobium-nz/intelliman"
            and os.environ["GITHUB_REF"] == "refs/heads/main"
            and os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch"
            and os.environ["GITHUB_RUN_ATTEMPT"] == "1" and stage in ("TEST", "PROD"))
    scope = require_scope(stage)
    now = datetime.now(timezone.utc)
    url, body = query(scope, stage, now)
    first, last = period(now)
    try:
        token = azure.az("account", "get-access-token", "--resource", "https://management.azure.com/",
                         "--subscription", os.environ["EXPECTED_SUBSCRIPTION"], "--query", "accessToken")
        private = readback(request(url, body, token), now)
    except (ValueError, InvalidOperation, RuntimeError, KeyError, TypeError, AttributeError,
            OSError, http.client.HTTPException):
        private = {"start": first, "end": last, "rows": {}}
    # The public repo cannot be a private billing ledger. The returned actual
    # amounts remain in process memory only; no artifact or log contains them.
    value = {"environment": stage, **summary(private)}
    public = json.dumps(value, sort_keys=True)
    print(public, flush=True)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as stream:
        stream.write("\n~~~json\n" + public + "\n~~~\n")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, RuntimeError, KeyError, TypeError, OSError, AttributeError):
        sys.exit("STOP - cost metadata query scope unavailable. No budget, provider credit, or resource changes.")
