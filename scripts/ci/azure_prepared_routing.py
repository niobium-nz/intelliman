"""Private metadata-only readback from the existing Azure Table catalogs."""
from email.utils import formatdate
import http.client
import json
import os
import re
import sys

import azure_test as azure
from azure_onboarding_window import require_scope
from prepared_routing import identity, reopen, require, unique
from prepared_route_plan import plan, summary

TABLES = {"Sender": "WhatsAppSenderOnboarding", "Reader": "WhatsAppReaderOnboarding"}


class Catalog:
    def __init__(self, stage, token, connect=http.client.HTTPSConnection):
        require(stage in ("TEST", "PROD") and isinstance(token, str) and bool(token))
        self.host = "intellimanstd" + stage.lower() + ".table.core.windows.net"
        self.stage = stage
        self.token = token
        self.connect = connect

    def read(self, role, partition, key):
        require(role in TABLES and re.fullmatch(r"[A-Za-z0-9._-]{1,160}", partition) is not None
                and partition.startswith(self.stage.title() + "-" + role + "-")
                and re.fullmatch(r"[A-Za-z0-9._-]{1,160}", key) is not None)
        path = TABLES[role] + "(PartitionKey='" + partition + "',RowKey='" + key + "')"
        connection = self.connect(self.host, timeout=25)
        try:
            connection.request("GET", "/" + path, headers={
                "Authorization": "Bearer " + self.token,
                "x-ms-version": "2019-02-02",
                "x-ms-date": formatdate(usegmt=True),
                "Accept": "application/json;odata=nometadata",
            })
            with connection.getresponse() as response:
                if response.status in (401, 403):
                    raise PermissionError("Scoped Azure Table read access is not available.")
                require(response.status == 200 and not response.getheader("x-ms-continuation-NextPartitionKey")
                        and not response.getheader("x-ms-continuation-NextRowKey"))
                raw = response.read(96 * 1024 + 1)
                require(0 < len(raw) <= 96 * 1024)
                return json.loads(raw, object_pairs_hook=unique)
        finally:
            connection.close()


def load(stage, revision):
    # Native GitHub environment authorization and the existing Azure scope
    # check happen before obtaining a Storage-audience token. No shared key,
    # stored credential, new role assignment or resource write is used.
    require_scope(stage)
    token = azure.az("account", "get-access-token", "--resource", "https://storage.azure.com/",
                     "--subscription", os.environ["EXPECTED_SUBSCRIPTION"], "--query", "accessToken")
    return reopen(Catalog(stage, token).read, stage, identity(revision))


def main():
    require(os.environ["GITHUB_REPOSITORY"] == "niobium-nz/intelliman"
            and os.environ["GITHUB_REF"] == "refs/heads/main"
            and os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch"
            and os.environ["GITHUB_RUN_ATTEMPT"] == "1")
    # No file or artifact contains the private returned values. An actual
    # installer can integrate load() within the same protected job rather than
    # hand them off through a public Actions artifact.
    result = summary(plan(load(os.environ["STAGE"], os.environ["PREPARED_REVISION"])))
    public = json.dumps(result, sort_keys=True)
    print(public, flush=True)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as stream:
        stream.write("\n~~~json\n" + public + "\n~~~\n")


if __name__ == "__main__":
    try:
        main()
    except PermissionError:
        sys.exit("STOP - existing deployment identity cannot read the scoped prepared sender or selected reader catalog. Verify the table-scoped read role; no change was made.")
    except (KeyError, ValueError, RuntimeError, OSError, TypeError, http.client.HTTPException):
        sys.exit("STOP - exact private prepared revision or current catalog bindings unavailable or changed. No activation or resource write.")
